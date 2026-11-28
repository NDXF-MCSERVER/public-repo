import io.netty.channel.Channel
import io.netty.channel.ChannelOption
import org.bukkit.Bukkit
import org.bukkit.entity.Player
import org.bukkit.event.EventHandler
import org.bukkit.event.EventPriority
import org.bukkit.event.HandlerList
import org.bukkit.event.Listener
import org.bukkit.event.player.PlayerJoinEvent
import org.bukkit.event.server.PluginDisableEvent
import org.bukkit.plugin.Plugin
import java.lang.reflect.Field
import java.lang.reflect.Method

// Bind host plugin (prefer Kite, fallback to first loaded plugin)
val hostPlugin: Plugin = Bukkit.getPluginManager().plugins.firstOrNull {
    it.name.equals("Kite", ignoreCase = true)
} ?: Bukkit.getPluginManager().plugins.first()

// Cache reflection metadata
var getHandleMethod: Method? = null
var listenerField: Field? = null
var connectionField: Field? = null
var channelField: Field? = null

/**
 * Recursively find field by type simple name across superclasses
 */
fun findFieldByTypeName(startClass: Class<*>, targetTypeSimpleName: String): Field? {
    var curr: Class<*>? = startClass
    while (curr != null && curr != Any::class.java) {
        val match = curr.declaredFields.firstOrNull { it.type.simpleName == targetTypeSimpleName }
        if (match != null) {
            match.isAccessible = true
            return match
        }
        curr = curr.superclass
    }
    return null
}

/**
 * Toggle TCP_NODELAY for player
 * enableNagle = true  -> TCP_NODELAY = false (Enable Nagle coalescing)
 * enableNagle = false -> TCP_NODELAY = true  (Restore Moonrise default)
 */
fun setPlayerNagle(player: Player, enableNagle: Boolean) {
    try {
        if (getHandleMethod == null) {
            getHandleMethod = player.javaClass.getMethod("getHandle")
        }
        val serverPlayer = getHandleMethod!!.invoke(player)

        if (listenerField == null) {
            listenerField = findFieldByTypeName(serverPlayer.javaClass, "ServerGamePacketListenerImpl")
                ?: throw IllegalStateException("Field ServerGamePacketListenerImpl not found")
        }
        val listener = listenerField!!.get(serverPlayer) ?: return

        if (connectionField == null) {
            connectionField = findFieldByTypeName(listener.javaClass, "Connection")
                ?: throw IllegalStateException("Field Connection not found")
        }
        val connection = connectionField!!.get(listener) ?: return

        if (channelField == null) {
            channelField = connection.javaClass.declaredFields.firstOrNull {
                Channel::class.java.isAssignableFrom(it.type)
            }?.apply { isAccessible = true }
                ?: throw IllegalStateException("Field Netty Channel not found")
        }
        val channel = channelField!!.get(connection) as? Channel ?: return

        if (channel.isOpen) {
            channel.eventLoop().execute { channel.config().setOption(ChannelOption.TCP_NODELAY, !enableNagle) }
        }
    } catch (e: Exception) {
        Bukkit.getLogger().warning("[NagleFix] Failed to update TCP_NODELAY for ${player.name}: ${e.message}")
    }
}

val nagleListener = object : Listener {
    // 1. Hook on PlayerJoinEvent before chunk packets
    @EventHandler(priority = EventPriority.MONITOR)
    fun onJoin(event: PlayerJoinEvent) {
        setPlayerNagle(event.player, enableNagle = true)
    }

    // 2. Restore default state on unload or shutdown
    @EventHandler(priority = EventPriority.MONITOR)
    fun onPluginDisable(event: PluginDisableEvent) {
        if (event.plugin == hostPlugin) {
            HandlerList.unregisterAll(this)
            Bukkit.getOnlinePlayers().forEach { player ->
                setPlayerNagle(player, enableNagle = false)
            }
            Bukkit.getLogger().info("[NagleFix] Unloaded and restored default state.")
        }
    }
}

// Register listener
Bukkit.getPluginManager().registerEvents(nagleListener, hostPlugin)

// Apply immediately to online players
Bukkit.getOnlinePlayers().forEach { player ->
    setPlayerNagle(player, enableNagle = true)
}

Bukkit.getLogger().info("[NagleFix] Enabled TCP Nagle (TCP_NODELAY=false); buffers managed by OS.")



onUnload {
    HandlerList.unregisterAll(nagleListener)
    Bukkit.getOnlinePlayers().forEach { player ->
        setPlayerNagle(player, enableNagle = false)
    }
    Bukkit.getLogger().info("[NagleFix] Script unloaded and restored default state.")
}
