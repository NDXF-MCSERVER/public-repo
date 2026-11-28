import com.google.gson.Gson
import io.papermc.paper.threadedregions.scheduler.ScheduledTask
import local.ndxf.plugin.foliaregiontps.RegionSnapshot
import net.kyori.adventure.text.Component
import net.kyori.adventure.text.format.NamedTextColor
import net.kyori.adventure.text.serializer.plain.PlainTextComponentSerializer
import org.bukkit.Bukkit
import org.bukkit.command.Command
import org.bukkit.command.CommandExecutor
import org.bukkit.command.CommandSender
import org.bukkit.command.PluginCommand
import org.bukkit.configuration.file.YamlConfiguration
import org.bukkit.plugin.Plugin
import java.io.*
import java.lang.reflect.Constructor
import java.lang.reflect.Method
import java.net.InetAddress
import java.net.ServerSocket
import java.net.Socket
import java.net.SocketException
import java.net.SocketTimeoutException
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64
import java.util.concurrent.*
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicReference

val TYPE_RESPONSE = 0
val TYPE_EXEC_COMMAND = 2
val TYPE_AUTH_RESPONSE = 2
val TYPE_AUTH = 3
val TYPE_EXT_STREAM_SUB = 10
val TYPE_EXT_STREAM_DATA = 11
val TYPE_EXT_HEARTBEAT_PING = 20
val TYPE_EXT_HEARTBEAT_ACK = 21

val scriptDir = File(plugin.dataFolder, "scripts/regiontps-stream")
val configFile = File(scriptDir, "config.yml")

if (!configFile.exists()) {
    val randomBytes = ByteArray(24).also { SecureRandom().nextBytes(it) }
    val generatedPwd = Base64.getUrlEncoder().withoutPadding().encodeToString(randomBytes)
    val defaultConfigText = """
        enabled: true
        host: "127.0.0.1"
        port: 25585
        password: "$generatedPwd"
        exclusive-command: "regiontps-stream-ctl"
        sample-interval-ms: 500
        heartbeat-interval-ms: 2000
        max-missed-heartbeats: 5
    """.trimIndent() + "\n"
    configFile.parentFile?.mkdirs()
    configFile.writeText(defaultConfigText, Charsets.UTF_8)
}

val cfg = YamlConfiguration.loadConfiguration(configFile)
val SERVICE_ENABLED = cfg.getBoolean("enabled", true)
val BIND_HOST = cfg.getString("host", "127.0.0.1")!!
val BIND_PORT = cfg.getInt("port", 25585)
val RCON_PASSWORD = cfg.getString("password", "")!!
val EXCLUSIVE_CMD_NAME = cfg.getString("exclusive-command", "regiontps-stream-ctl")!!
val SAMPLE_INTERVAL_MS = cfg.getLong("sample-interval-ms", 500L).coerceAtLeast(100L)
val HEARTBEAT_INTERVAL_MS = cfg.getLong("heartbeat-interval-ms", 2000L).coerceAtLeast(500L)
val MAX_MISSED_HEARTBEATS = cfg.getInt("max-missed-heartbeats", 5).coerceAtLeast(8)

val gson = Gson()
val targetPlugin = server.pluginManager.getPlugin("FoliaRegionTpsExport")
    ?: error("[RegionStream] Main plugin FoliaRegionTpsExport not found")

val serviceField = targetPlugin.javaClass.getDeclaredField("snapshotService").apply { isAccessible = true }
@Volatile var cachedSnapshotService: Any? = null
fun getSnapshotService(): Any? {
    val cur = cachedSnapshotService
    if (cur != null) return cur
    val fetched = serviceField.get(targetPlugin)
    if (fetched != null) cachedSnapshotService = fetched
    return fetched
}

val modeEnumClass = Class.forName(
    "local.ndxf.plugin.foliaregiontps.EntityStatisticsMode",
    true,
    targetPlugin.javaClass.classLoader
)
val enumConsts = modeEnumClass.enumConstants
val modeNone = enumConsts.first { it.toString() == "NONE" }
val modeTop10 = enumConsts.first { it.toString() == "TOP_10" }
val modeAll = enumConsts.first { it.toString() == "ALL" }

val svcClass = Class.forName("local.ndxf.plugin.foliaregiontps.RegionSnapshotService", true, targetPlugin.javaClass.classLoader)
val collectMethod: Method = svcClass.getDeclaredMethod("collect", modeEnumClass).apply {
    isAccessible = true
}

val pluginCl = targetPlugin.javaClass.classLoader
val queryParserClass = Class.forName("local.ndxf.plugin.foliaregiontps.RegionTpsQueryParser", true, pluginCl)
val parseQueryMethod = queryParserClass.getDeclaredMethod("parse", Array<String>::class.java).apply { isAccessible = true }
val querySuccessClass = Class.forName("local.ndxf.plugin.foliaregiontps.RegionTpsQueryParseResult\$Success", true, pluginCl)
val queryFailureClass = Class.forName("local.ndxf.plugin.foliaregiontps.RegionTpsQueryParseResult\$Failure", true, pluginCl)
val getQueryMethod = querySuccessClass.getDeclaredMethod("query").apply { isAccessible = true }
val getFailMsgMethod = queryFailureClass.getDeclaredMethod("message").apply { isAccessible = true }
val queryClass = Class.forName("local.ndxf.plugin.foliaregiontps.RegionTpsQuery", true, pluginCl)
val queryParseCache = ConcurrentHashMap<String, Any>()
val queryMatchesMethod = queryClass.getDeclaredMethod("matches", RegionSnapshot.RegionEntry::class.java).apply { isAccessible = true }
val queryReqModeMethod = queryClass.getDeclaredMethod("requiredEntityStatisticsMode").apply { isAccessible = true }


val authorizedRconSenders = ConcurrentHashMap.newKeySet<CommandSender>()

fun registerExclusiveCommand() {
    val cmdMapField = Bukkit.getServer().javaClass.getDeclaredField("commandMap").apply { isAccessible = true }
    val commandMap = cmdMapField.get(Bukkit.getServer()) as org.bukkit.command.SimpleCommandMap

    val constructor: Constructor<PluginCommand> = PluginCommand::class.java
        .getDeclaredConstructor(String::class.java, Plugin::class.java)
        .apply { isAccessible = true }

    val pluginCmd = constructor.newInstance(EXCLUSIVE_CMD_NAME, plugin)
    pluginCmd.description = "Internal exclusive control command for RegionStream RCON"
    pluginCmd.setExecutor(CommandExecutor { sender, _, _, args ->
        if (sender !in authorizedRconSenders) {
            sender.sendMessage(Component.text(
                "Security Denied: /$EXCLUSIVE_CMD_NAME is restricted to authenticated RegionStream RCON sessions.",
                NamedTextColor.RED
            ))
            return@CommandExecutor true
        }
        val action = args.firstOrNull()?.uppercase() ?: "STATUS"
        when (action) {
            "STATUS" -> sender.sendMessage(Component.text(
                "ActiveSessions=${allSessions.size}, StreamSubscribers=${subscribers.size}, Sampling=${samplerTask != null}"
            ))
            else -> sender.sendMessage(Component.text("Unknown stream-ctl action: $action"))
        }
        true
    })
    commandMap.register("regionstream", pluginCmd)
}

fun unregisterExclusiveCommand() {
    runCatching {
        val cmdMapField = Bukkit.getServer().javaClass.getDeclaredField("commandMap").apply { isAccessible = true }
        val commandMap = cmdMapField.get(Bukkit.getServer()) as org.bukkit.command.SimpleCommandMap
        val knownCommandsField = org.bukkit.command.SimpleCommandMap::class.java
            .getDeclaredField("knownCommands")
            .apply { isAccessible = true }
        @Suppress("UNCHECKED_CAST")
        val knownCommands = knownCommandsField.get(commandMap) as MutableMap<String, Command>
        knownCommands.remove(EXCLUSIVE_CMD_NAME)
        knownCommands.remove("regionstream:$EXCLUSIVE_CMD_NAME")
    }
}

var serverSocket: ServerSocket? = null
var samplerTask: ScheduledTask? = null
var heartbeatTask: ScheduledTask? = null
val samplerLock = Any()
val isSampling = AtomicBoolean(false)
val lastHeavyQueryMs = java.util.concurrent.atomic.AtomicLong(0L)

class ClientSession(val socket: Socket) {
    val remoteAddr: String = socket.remoteSocketAddress?.toString() ?: "unknown"
    val controlQueue = ConcurrentLinkedQueue<ByteArray>()
    val latestSnapshot = AtomicReference<ByteArray?>(null)
    val chunkBatchQueue = ConcurrentLinkedQueue<ByteArray>()
    val writeSignal = Semaphore(0)
    val missedHeartbeats = AtomicInteger(0)
    val heartbeatSeq = AtomicInteger(0)
    val closed = AtomicBoolean(false)

    @Volatile var authenticated = false
    @Volatile var streaming = false
    @Volatile var detailMode = "NONE"
    @Volatile var targetChunkRid: Long = -1L
    @Volatile var mapZoom: Int = 2
    @Volatile var activeQueryCond: String = ""

    val isActive: Boolean get() = !closed.get() && !socket.isClosed
    private fun notifyWriter() { if (writeSignal.availablePermits() == 0) writeSignal.release() }

    fun pushLatestSnapshot(packedFrame: ByteArray) {
        if (!isActive || !streaming) return
        latestSnapshot.set(packedFrame)
        notifyWriter()
    }

    fun sendControlPacket(id: Int, type: Int, payload: ByteArray = ByteArray(0)) {
        if (!isActive) return
        controlQueue.offer(packRconFrame(id, type, payload))
        notifyWriter()
    }

    fun close(reason: String) {
        if (!closed.compareAndSet(false, true)) return
        streaming = false
        controlQueue.clear()
        latestSnapshot.set(null)
        chunkBatchQueue.clear()
        notifyWriter()
        allSessions.remove(this)
        if (subscribers.remove(this)) {
            updateSamplerState()
        }
        runCatching {
            if (!socket.isClosed) socket.close()
        }
        println("[RegionStream] Client disconnected ($remoteAddr) | Reason: $reason | Subscribers: ${subscribers.size}")
    }
}

val allSessions = ConcurrentHashMap.newKeySet<ClientSession>()
val subscribers = ConcurrentHashMap.newKeySet<ClientSession>()

fun packRconFrame(id: Int, type: Int, payload: ByteArray): ByteArray {
    val packetLen = 4 + 4 + payload.size + 2
    return ByteBuffer.allocate(4 + packetLen)
        .order(ByteOrder.LITTLE_ENDIAN)
        .putInt(packetLen)
        .putInt(id)
        .putInt(type)
        .put(payload)
        .put(0)
        .put(0)
        .array()
}

fun hasActiveStreamSubscribers(): Boolean {
    return subscribers.any { it.isActive && it.streaming }
}

fun updateSamplerState() {
    synchronized(samplerLock) {
        val activeNeed = hasActiveStreamSubscribers()
        if (activeNeed && samplerTask == null) {
            if (threadMxBean.isThreadCpuTimeSupported && !threadMxBean.isThreadCpuTimeEnabled) {
                threadMxBean.isThreadCpuTimeEnabled = true
            }
            println("[RegionStream] Active DataStream subscriber detected, starting Region sampler (interval: ${SAMPLE_INTERVAL_MS}ms)")
            samplerTask = server.asyncScheduler.runAtFixedRate(plugin, { _ ->
                if (!hasActiveStreamSubscribers()) {
                    updateSamplerState()
                    return@runAtFixedRate
                }
                if (!isSampling.compareAndSet(false, true)) return@runAtFixedRate

                val requiredMode = when {
                    subscribers.any { it.streaming && it.detailMode == "EXTENSIVE" } -> "EXTENSIVE"
                    subscribers.any { it.streaming && it.detailMode == "DETAIL" } -> "DETAIL"
                    else -> "NONE"
                }

                val activeSub = subscribers.firstOrNull { it.streaming && it.targetChunkRid >= 0L }
                val activeTargetRid = activeSub?.targetChunkRid ?: -1L
                val activeZoom = activeSub?.mapZoom ?: 2
                val activeQ = subscribers.firstOrNull { it.streaming && it.activeQueryCond.isNotBlank() }?.activeQueryCond ?: ""
                if (activeQ.isNotBlank() || requiredMode == "EXTENSIVE") {
                    val nowMs = System.currentTimeMillis()
                    if (nowMs - lastHeavyQueryMs.get() < 1200L) {
                        isSampling.set(false)
                        return@runAtFixedRate
                    }
                    lastHeavyQueryMs.set(nowMs)
                }
                fetchCompactSnapshotFrames(requiredMode, activeTargetRid, activeZoom, activeQ).whenComplete { frames, ex ->
                    isSampling.set(false)
                    if (ex != null || frames.isNullOrEmpty() || !hasActiveStreamSubscribers()) return@whenComplete
                    for (sub in subscribers) {
                        if (!sub.isActive || !sub.streaming) continue
                        if (sub.latestSnapshot.get() == null) {
                            sub.pushLatestSnapshot(frames[0])
                        }
                        if (frames.size > 1 && sub.chunkBatchQueue.isEmpty()) {
                            for (i in 1 until frames.size) {
                                sub.chunkBatchQueue.offer(frames[i])
                            }
                            sub.sendControlPacket(0, TYPE_EXT_HEARTBEAT_PING)
                        }
                    }
                }
            }, 50L, SAMPLE_INTERVAL_MS, TimeUnit.MILLISECONDS)
        } else if (!activeNeed && samplerTask != null) {
            samplerTask?.cancel()
            samplerTask = null
            isSampling.set(false)
            prevWorkerCpuNs.clear()
            println("[RegionStream] No active DataStream subscribers, sampler stopped and cache cleared.")
        }
    }
}

val threadMxBean = java.lang.management.ManagementFactory.getThreadMXBean()
val prevWorkerCpuNs = ConcurrentHashMap<Long, Pair<Long, Long>>()

fun collectWorkerLoads(): List<Map<String, Any>> {
    var root = Thread.currentThread().threadGroup
    while (root.parent != null) root = root.parent
    var threads = arrayOfNulls<Thread>(root.activeCount() * 2 + 64)
    var count = root.enumerate(threads, true)
    while (count >= threads.size) {
        threads = arrayOfNulls(threads.size * 2)
        count = root.enumerate(threads, true)
    }

    val nowNs = System.nanoTime()
    val workers = ArrayList<Map<String, Any>>()
    val prefix = "Folia Region Scheduler Thread #"

    for (t in threads) {
        if (t == null) continue
        val rawName = t.name
        if (rawName.startsWith(prefix)) {
            val wrkId = rawName.removePrefix(prefix).trim()
            val tid = t.threadId()
            var loadPct = 0.0
            val curCpuNs = threadMxBean.getThreadCpuTime(tid)
            if (curCpuNs >= 0L) {
                val prev = prevWorkerCpuNs.put(tid, curCpuNs to nowNs)
                if (prev != null && nowNs > prev.second) {
                    val deltaCpu = (curCpuNs - prev.first).coerceAtLeast(0L)
                    val deltaWall = nowNs - prev.second
                    loadPct = (deltaCpu.toDouble() / deltaWall.toDouble() * 100.0).coerceIn(0.0, 100.0)
                }
            }
            workers.add(linkedMapOf(
                "wrk" to wrkId,
                "load" to Math.round(loadPct * 10.0) / 10.0
            ))
        }
    }
    return workers.sortedBy { it["wrk"].toString().toIntOrNull() ?: 999 }
}

fun probeRegionWorkerIds(snap: RegionSnapshot): CompletableFuture<Map<Long, String>> {
    val result = ConcurrentHashMap<Long, String>()
    val futures = snap.regions().map { r ->
        val f = CompletableFuture<Void>()
        val nsKey = org.bukkit.NamespacedKey.fromString(r.worldKey())
        val world = (if (nsKey != null) Bukkit.getWorld(nsKey) else null)
            ?: Bukkit.getWorld(r.worldKey())
            ?: Bukkit.getWorld(r.worldKey().substringBefore(":"))
        if (world == null) {
            result[r.regionId()] = "-"
            f.complete(null)
        } else {
            runCatching {
                server.regionScheduler.run(plugin, world, r.center().chunkX(), r.center().chunkZ()) { _ ->
                    val tName = Thread.currentThread().name
                    val idx = tName.lastIndexOf("#")
                    result[r.regionId()] = if (idx >= 0) tName.substring(idx + 1) else "-"
                    f.complete(null)
                }
            }.onFailure {
                result[r.regionId()] = "-"
                f.complete(null)
            }
        }
        f
    }
    return CompletableFuture.allOf(*futures.toTypedArray()).thenApply { result }
}

fun classifyChunkFeature(
    world: org.bukkit.World, bx: Int, bz: Int, surfY: Int,
    ents: Array<out org.bukkit.entity.Entity>, tiles: Array<out org.bukkit.block.BlockState>
): String {
    var storage = 0
    var redstone = 0
    for (te in tiles) {
        val n = te.type.name
        if (n.contains("HOPPER") || n.contains("CHEST") || n.contains("BARREL") || n.contains("SHULKER")) storage++
        else if (n.contains("COMPARATOR") || n.contains("DAYLIGHT") || n.contains("SCULK") || n.contains("SPAWNER") || n.contains("DISPENSER") || n.contains("DROPPER") || n.contains("CRAFTER") || n.contains("PISTON") || n.contains("COMMAND_BLOCK")) redstone++
    }
    var items = 0
    var mobs = 0
    for (e in ents) {
        if (e.type.name == "ITEM" || e.type.name == "EXPERIENCE_ORB") items++
        else if (e is org.bukkit.entity.LivingEntity && e !is org.bukkit.entity.Player) mobs++
    }
    if (items >= 40) return "P"
    if (redstone >= 24) return "R"
    if (storage >= 20) return "H"
    if (mobs >= 35) return "F"
    if (tiles.size >= 6) return "B"

    val topBlock = runCatching { world.getBlockAt(bx, surfY, bz).type.name }.getOrDefault("")
    val biome = runCatching { world.getBiome(bx, surfY, bz).key.key.uppercase() }.getOrDefault("")
    return when {
        topBlock.contains("WATER") || topBlock.contains("KELP") || biome.contains("OCEAN") || biome.contains("RIVER") -> "W"
        topBlock.contains("LAVA") || topBlock.contains("NETHER") || topBlock.contains("BASALT") -> "L"
        topBlock.contains("SNOW") || topBlock.contains("ICE") || biome.contains("SNOW") || biome.contains("FROZEN") -> "I"
        topBlock.contains("SAND") || topBlock.contains("TERRACOTTA") || biome.contains("DESERT") || biome.contains("BADLANDS") -> "S"
        topBlock.contains("END_STONE") || biome.contains("END") -> "E"
        topBlock.contains("STONE") || topBlock.contains("DEEPSLATE") || surfY > 115 -> "M"
        else -> "G"
    }
}

fun collectRegionChunksDetail(snap: RegionSnapshot, targetRid: Long, zoom: Int = 2, playerChunkMap: Map<String, List<Int>> = emptyMap()): CompletableFuture<List<List<Any>>> {
    if (targetRid < 0L) return CompletableFuture.completedFuture(emptyList())
    val targetRegion = snap.regions().firstOrNull { it.regionId() == targetRid }
        ?: return CompletableFuture.completedFuture(emptyList())

    val nsKey = org.bukkit.NamespacedKey.fromString(targetRegion.worldKey())
    val world = (if (nsKey != null) Bukkit.getWorld(nsKey) else null)
        ?: Bukkit.getWorld(targetRegion.worldKey())
        ?: Bukkit.getWorld(targetRegion.worldKey().substringBefore(":"))
        ?: return CompletableFuture.completedFuture(emptyList())

    val future = CompletableFuture<List<List<Any>>>()
    try {
        server.regionScheduler.run(plugin, world, targetRegion.center().chunkX(), targetRegion.center().chunkZ()) { _ ->
            try {
                val rawChunks = ArrayList<List<Any>>()
                val visited = HashSet<Long>()
                val queue = ArrayDeque<Pair<Int, Int>>()
                fun enqueueSeed(cx: Int, cz: Int) {
                    if (Bukkit.isOwnedByCurrentRegion(world, cx, cz) && world.isChunkLoaded(cx, cz)) {
                        val key = (cx.toLong() shl 32) or (cz.toLong() and 0xFFFFFFFFL)
                        if (visited.add(key)) queue.addLast(cx to cz)
                    }
                }
                enqueueSeed(targetRegion.center().chunkX(), targetRegion.center().chunkZ())
                for (pName in targetRegion.players()) {
                    val pChk = playerChunkMap[pName]
                    if (pChk != null && pChk.size >= 2) enqueueSeed(pChk[0], pChk[1])
                }
                val targetChunks = ArrayList<org.bukkit.Chunk>()
                while (queue.isNotEmpty() && targetChunks.size < 4096) {
                    val (cx, cz) = queue.removeFirst()
                    targetChunks.add(world.getChunkAt(cx, cz))
                    for (dx in -1..1) {
                        for (dz in -1..1) {
                            if (dx != 0 || dz != 0) enqueueSeed(cx + dx, cz + dz)
                        }
                    }
                }
                for (chunk in targetChunks) {
                    if (!Bukkit.isOwnedByCurrentRegion(world, chunk.x, chunk.z)) continue

                    val ents = chunk.entities
                    val tiles = chunk.tileEntities
                    val bx = (chunk.x shl 4) + 8
                    val bz = (chunk.z shl 4) + 8
                    val isNether = world.environment == org.bukkit.World.Environment.NETHER
                    val surfY = if (isNether) {
                        var ny = 31
                        for (y in 110 downTo 28) {
                            val m = world.getBlockAt(bx, y, bz).type
                            if (!m.isAir && m != org.bukkit.Material.BEDROCK) { ny = y; break }
                        }
                        ny
                    } else {
                        runCatching { world.getHighestBlockYAt(bx, bz) }.getOrDefault(64)
                    }

                    val featureCode = if (ents.isEmpty() && tiles.isEmpty()) {
                        val bName = runCatching { world.getBlockAt(bx, surfY, bz).type.name }.getOrDefault("")
                        when {
                            bName.contains("WATER") || bName.contains("KELP") -> "W"
                            bName.contains("LAVA") -> "L"
                            isNether -> "N"
                            bName.contains("SNOW") || bName.contains("ICE") -> "I"
                            bName.contains("SAND") || bName.contains("TERRACOTTA") -> "S"
                            bName.contains("END_STONE") -> "E"
                            bName.contains("STONE") || surfY > 115 -> "M"
                            else -> "G"
                        }
                    } else {
                        classifyChunkFeature(world, bx, bz, surfY, ents, tiles)
                    }

                    var topStr = ""
                    if (ents.isNotEmpty() || tiles.isNotEmpty()) {
                        val counts = HashMap<String, Int>()
                        for (e in ents) counts[e.type.key.key] = (counts[e.type.key.key] ?: 0) + 1
                        for (te in tiles) counts[te.type.key.key] = (counts[te.type.key.key] ?: 0) + 1
                        topStr = counts.entries.sortedByDescending { it.value }.take(3).joinToString(",") { "${it.key}:${it.value}" }
                    }

                    var pinStr = ""
                    if (zoom >= 3 && (ents.isNotEmpty() || tiles.isNotEmpty())) {
                        val pinLoc = tiles.firstOrNull()?.location ?: ents.firstOrNull()?.location
                        if (pinLoc != null) pinStr = "${pinLoc.blockX},${pinLoc.blockY},${pinLoc.blockZ}"
                    }

                    rawChunks.add(listOf(
                        chunk.x, chunk.z, surfY, featureCode,
                        ents.size, tiles.size, (ents.size + tiles.size * 2),
                        topStr, pinStr
                    ))
                }

                rawChunks.sortByDescending { it.get(6) as Int }
                future.complete(rawChunks)
            } catch (inner: Throwable) {
                println("[RegionStream] Chunk scan error: ${inner.javaClass.simpleName}: ${inner.message}")
                future.complete(emptyList())
            }
        }
    } catch (outer: Throwable) {
        println("[RegionStream] Scheduler error: ${outer.javaClass.simpleName}: ${outer.message}")
        future.complete(emptyList())
    }
    return future
}

fun collectPlayerChunkCoordsSafely(): CompletableFuture<Map<String, List<Int>>> {
    val players = Bukkit.getOnlinePlayers().toList()
    if (players.isEmpty()) return CompletableFuture.completedFuture(emptyMap())
    val result = ConcurrentHashMap<String, List<Int>>()
    val futures = players.map { p ->
        val cf = CompletableFuture<Void>()
        val scheduled = runCatching {
            p.scheduler.run(plugin, { _ ->
                runCatching {
                    val loc = p.location
                    result[p.name] = listOf(loc.blockX shr 4, loc.blockZ shr 4)
                }
                cf.complete(null)
            }, { cf.complete(null) })
        }.getOrNull()
        if (scheduled == null) cf.complete(null)
        cf
    }
    return CompletableFuture.allOf(*futures.toTypedArray()).thenApply { result }
}

fun fetchCompactSnapshotFrames(detailMode: String, targetChunkRid: Long = -1L, zoom: Int = 2, queryCond: String = ""): CompletableFuture<List<ByteArray>> {
    if (!hasActiveStreamSubscribers()) {
        return CompletableFuture.failedFuture(IllegalStateException("No active stream subscribers"))
    }
    var parsedQueryObj: Any? = null
    var queryErrStr = ""
    if (queryCond.isNotBlank()) {
        val rawArg = if ((queryCond.startsWith("\"") && queryCond.endsWith("\"")) || (queryCond.startsWith("'") && queryCond.endsWith("'"))) queryCond else "\"$queryCond\""
        val resObj = queryParseCache.computeIfAbsent(rawArg) { parseQueryMethod.invoke(null, arrayOf(it)) }
        if (querySuccessClass.isInstance(resObj)) {
            parsedQueryObj = getQueryMethod.invoke(resObj)
        } else if (queryFailureClass.isInstance(resObj)) {
            queryErrStr = getFailMsgMethod.invoke(resObj)?.toString() ?: "Invalid query"
        }
    }
    val qReqMode = if (parsedQueryObj != null) queryReqModeMethod.invoke(parsedQueryObj) else modeNone
    val modeObj = when {
        detailMode == "EXTENSIVE" || qReqMode == modeAll -> modeAll
        detailMode == "DETAIL" -> modeTop10
        else -> modeNone
    }
    @Suppress("UNCHECKED_CAST")
    val future = run { val svcObj = getSnapshotService() ?: return CompletableFuture.failedFuture(IllegalStateException("SnapshotService not ready")); collectMethod.invoke(svcObj, modeObj) } as CompletableFuture<RegionSnapshot>

    return future.thenCompose { snap ->
        collectPlayerChunkCoordsSafely().thenCompose { playerChunkMap ->
            probeRegionWorkerIds(snap).thenCombine(collectRegionChunksDetail(snap, targetChunkRid, zoom, playerChunkMap)) { wrkMap, chunksDetail ->
            var totalChunks = 0
                        var totalEntities = 0
            var totalUtil = 0.0
            var worstTps = 20.0
            var worstMspt = 0.0

            val targetRegions = if (parsedQueryObj != null) {
                snap.regions().filter { queryMatchesMethod.invoke(parsedQueryObj, it) == true }
            } else {
                snap.regions()
            }
            val regionList = targetRegions.map { r ->
                val t15 = r.timings().fifteenSeconds()
                val t1m = r.timings().oneMinute()
                val t5m = r.timings().fiveMinutes()
                totalChunks += r.stats().chunks()
                totalEntities += r.stats().entities()
                totalUtil += t15.utilisation()
                if (t15.tps() < worstTps) worstTps = t15.tps()
                if (t15.mspt() > worstMspt) worstMspt = t15.mspt()

                val entryMap = linkedMapOf<String, Any>(
                    "rid" to r.regionId(),
                    "wrk" to (wrkMap[r.regionId()] ?: "-"),
                    "world" to r.worldKey(),
                    "center" to listOf(r.center().blockX(), r.center().displayY(), r.center().blockZ()),
                    "chunk" to listOf(r.center().chunkX(), r.center().chunkZ()),
                    "util_15s" to Math.round(t15.utilisation() * 1000.0) / 10.0,
                    "tps_15s" to Math.round(t15.tps() * 100.0) / 100.0,
                    "tps_1m" to Math.round(t1m.tps() * 100.0) / 100.0,
                    "tps_5m" to Math.round(t5m.tps() * 100.0) / 100.0,
                    "mspt_15s" to Math.round(t15.mspt() * 100.0) / 100.0,
                    "ent" to r.stats().entities(),
                    "plr" to r.stats().players(),
                    "chk" to r.stats().chunks(),
                    "players" to r.players(), "player_chunks" to r.players().mapNotNull { pName -> playerChunkMap[pName] }
                )
                if (detailMode != "NONE" && snap.includesEntityStatistics()) {
                    entryMap["entity_counts"] = r.entityCounts().associate { it.entityId() to it.count() }
                }
                entryMap
            }

            val workerList = collectWorkerLoads()
            val rt = Runtime.getRuntime()
            val root = linkedMapOf(
                "ts" to snap.generatedAt().toEpochMilli(),
                "global" to linkedMapOf(
                    "tps" to Math.round(worstTps * 100.0) / 100.0,
                    "mspt" to Math.round(worstMspt * 100.0) / 100.0,
                    "global_load" to (if (workerList.isEmpty()) 0.0 else Math.round(workerList.sumOf { (it["load"] as? Number)?.toDouble() ?: 0.0 } / workerList.size * 10.0) / 10.0),
                    "ram_used_mb" to (rt.totalMemory() - rt.freeMemory()) / (1024 * 1024),
                    "ram_max_mb" to rt.maxMemory() / (1024 * 1024),
                    "regions" to snap.regionCount(),
                    "entities" to totalEntities,
                    "players" to snap.onlinePlayers(),
                    "chunks" to totalChunks,
                    "worker_count" to workerList.size,
                    "workers" to workerList
                ),
                "regions" to regionList
            )
            val allChunksDetail = chunksDetail
            if (parsedQueryObj != null) {
                root["query_rids"] = targetRegions.map { it.regionId() }
            }
            if (queryErrStr.isNotEmpty()) root["query_err"] = queryErrStr
            val frames = ArrayList<ByteArray>()
            frames.add(packRconFrame(0, TYPE_EXT_STREAM_DATA, gson.toJson(root).toByteArray(Charsets.UTF_8)))
            if (targetChunkRid >= 0L && allChunksDetail.isNotEmpty()) {
                val batchSize = 2500
                var seq = 1
                var idx = 0
                while (idx < allChunksDetail.size) {
                    val end = minOf(idx + batchSize, allChunksDetail.size)
                    val batchPayload = linkedMapOf<String, Any>(
                        "rid" to targetChunkRid,
                        "chunks_detail" to allChunksDetail.subList(idx, end)
                    )
                    frames.add(packRconFrame(seq++, TYPE_EXT_STREAM_DATA, gson.toJson(batchPayload).toByteArray(Charsets.UTF_8)))
                    idx = end
                }
            }
            frames
        }
    }
}
}

fun handleClientSession(session: ClientSession) {
    server.asyncScheduler.runNow(plugin) { _ ->
        try {
            val out = BufferedOutputStream(session.socket.outputStream, 24576)
            while (session.isActive) {
                session.writeSignal.acquire()
                session.writeSignal.drainPermits()
                if (!session.isActive) break
                while (session.isActive) {
                    val ctrl = session.controlQueue.poll()
                    if (ctrl != null) { out.write(ctrl); out.flush(); continue }
                    val snapshot = session.latestSnapshot.getAndSet(null)
                    if (snapshot != null) { out.write(snapshot); out.flush(); continue }
                    val chunkBatch = session.chunkBatchQueue.poll()
                    if (chunkBatch != null) { out.write(chunkBatch); out.flush(); continue }
                    break
                }
            }
        } catch (e: SocketException) {
            session.close("Write channel RST/Broken Pipe (${e.message})")
        } catch (e: IOException) {
            session.close("Write channel I/O error (${e.message})")
        } catch (_: InterruptedException) {
            Thread.currentThread().interrupt()
            session.close("Write thread interrupted")
        }
    }

    try {
        session.socket.soTimeout = 5000
        val input = DataInputStream(BufferedInputStream(session.socket.inputStream))
        val lenBuf = ByteArray(4)

        while (session.isActive) {
            input.readFully(lenBuf)
            val length = ByteBuffer.wrap(lenBuf).order(ByteOrder.LITTLE_ENDIAN).int

            if (length < 10 || length > 16777216) {
                session.close("Invalid frame length ($length)")
                break
            }

            val body = ByteArray(length)
            input.readFully(body)
            val buf = ByteBuffer.wrap(body).order(ByteOrder.LITTLE_ENDIAN)
            val reqId = buf.int
            val type = buf.int
            val payloadBytes = ByteArray(length - 10)
            buf.get(payloadBytes)
            val payloadStr = String(payloadBytes, Charsets.UTF_8)

            if (!session.authenticated) {
                if (RCON_PASSWORD.isNotEmpty() && type == TYPE_AUTH && MessageDigest.isEqual(
                        RCON_PASSWORD.toByteArray(Charsets.UTF_8),
                        payloadBytes
                    )
                ) {
                    session.authenticated = true
                    session.socket.soTimeout = 0
                    session.sendControlPacket(reqId, TYPE_AUTH_RESPONSE)
                    println("[RegionStream] Client authenticated (${session.remoteAddr})")
                } else {
                    session.sendControlPacket(-1, TYPE_AUTH_RESPONSE)
                    Thread.sleep(50)
                    session.close("Authentication failed (invalid password or non-AUTH packet)")
                    break
                }
                continue
            }

            when (type) {
                TYPE_EXEC_COMMAND -> {
                    server.globalRegionScheduler.execute(plugin) {
                        var replyStr = ""
                        try {
                            val craftServer = server
                            val nmsServer = craftServer.javaClass.getMethod("getServer").invoke(craftServer)
                            val rconSourceClass = Class.forName("net.minecraft.server.rcon.RconConsoleSource", true, nmsServer.javaClass.classLoader)
                            val ctor = rconSourceClass.declaredConstructors.first().apply { isAccessible = true }
                            val cArgs = ctor.parameterTypes.map { pt ->
                                when {
                                    pt.isInstance(nmsServer) -> nmsServer
                                    pt == java.net.SocketAddress::class.java || pt == java.net.InetSocketAddress::class.java -> java.net.InetSocketAddress("127.0.0.1", 0)
                                    else -> null
                                }
                            }.toTypedArray()
                            val rconSource = ctor.newInstance(*cArgs)
                            val craftRconClass = Class.forName("org.bukkit.craftbukkit.command.CraftRemoteConsoleCommandSender", true, craftServer.javaClass.classLoader)
                            val craftCtor = craftRconClass.declaredConstructors.first().apply { isAccessible = true }
                            val baseSender = craftCtor.newInstance(rconSource) as org.bukkit.command.CommandSender
                            val bufField = rconSourceClass.declaredFields.first { it.type == StringBuffer::class.java }.apply { isAccessible = true }
                            val strBuf = bufField.get(rconSource) as StringBuffer

                            authorizedRconSenders.add(baseSender)
                            try {
                                server.dispatchCommand(baseSender, payloadStr)
                            } finally {
                                authorizedRconSenders.remove(baseSender)
                            }
                            replyStr = strBuf.toString()
                        } catch (err: Throwable) {
                            replyStr = "Command Error: ${err.javaClass.simpleName}: ${err.message}"
                        }
                        session.sendControlPacket(
                            reqId,
                            TYPE_RESPONSE,
                            replyStr.toByteArray(Charsets.UTF_8)
                        )
                    }
                }

                TYPE_EXT_STREAM_SUB -> {
                    val cmd = payloadStr.trim().uppercase()
                    if (cmd == "STOP") {
                        session.streaming = false
                        subscribers.remove(session)
                        updateSamplerState()
                        session.sendControlPacket(reqId, TYPE_RESPONSE, "STREAM_STOPPED".toByteArray(Charsets.UTF_8))
                    } else {
                        val parts = cmd.split(":")
                        val modePart = parts.getOrElse(1) { "NONE" }
                        session.detailMode = when (modePart) {
                            "EXTENSIVE" -> "EXTENSIVE"
                            "DETAIL" -> "DETAIL"
                            else -> "NONE"
                        }
                        session.targetChunkRid = parts.getOrNull(2)?.toLongOrNull() ?: -1L
                        session.mapZoom = (parts.getOrNull(3)?.toIntOrNull() ?: 2).coerceIn(1, 3)
                        session.activeQueryCond = payloadStr.trim().split(":", limit = 5).getOrElse(4) { "" }
                        session.missedHeartbeats.set(0)
                        session.streaming = true
                        subscribers.add(session)
                        updateSamplerState()
                        session.sendControlPacket(
                            reqId,
                            TYPE_RESPONSE,
                            "STREAM_ACTIVE:${session.detailMode}".toByteArray(Charsets.UTF_8)
                        )
                    }
                }

                TYPE_EXT_HEARTBEAT_ACK -> {
                    session.missedHeartbeats.set(0)
                }

                else -> {}
            }
        }
    } catch (_: EOFException) {
        session.close("Normal disconnect (TCP FIN / EOF)")
    } catch (_: SocketTimeoutException) {
        session.close("Auth phase timeout (SO_TIMEOUT)")
    } catch (e: SocketException) {
        session.close("Connection reset by peer (TCP RST: ${e.message})")
    } catch (e: Exception) {
        session.close("Read error (${e.javaClass.simpleName}: ${e.message})")
    }
}

var bootTask: ScheduledTask? = null
fun startStreamService() {
    if (!SERVICE_ENABLED) {
        println("[RegionStream] Service is disabled in ${configFile.name}.")
        return
    }

    if (!"127.0.0.1".equals(BIND_HOST) && !"localhost".equals(BIND_HOST, ignoreCase = true)) {
        println("[RegionStream] WARNING: Bound to non-loopback address ($BIND_HOST). Ensure firewall rules are configured!")
    }

    registerExclusiveCommand()

    server.asyncScheduler.runNow(plugin) { _ ->
        try {
            val ss = ServerSocket(BIND_PORT, 50, InetAddress.getByName(BIND_HOST))
            serverSocket = ss
            println("[RegionStream] Extended RCON & DataStream service listening on $BIND_HOST:$BIND_PORT")

            while (!ss.isClosed) {
                val clientSocket = ss.accept().apply {
                    keepAlive = true
                    sendBufferSize = 32768
                    receiveBufferSize = 32768
                }
                val session = ClientSession(clientSocket)
                allSessions.add(session)
                server.asyncScheduler.runNow(plugin) { _ -> handleClientSession(session) }
            }
        } catch (e: IOException) {
            if (serverSocket != null && !serverSocket!!.isClosed) {
                println("[RegionStream] Listener exception: ${e.message}")
            }
        }
    }

    heartbeatTask = server.asyncScheduler.runAtFixedRate(plugin, { _ ->
        for (sub in subscribers) {
            val missed = sub.missedHeartbeats.incrementAndGet()
            if (missed > MAX_MISSED_HEARTBEATS) {
                sub.close("Heartbeat timeout ($MAX_MISSED_HEARTBEATS consecutive missed ACKs)")
            } else {
                val seq = sub.heartbeatSeq.incrementAndGet()
                sub.sendControlPacket(seq, TYPE_EXT_HEARTBEAT_PING)
            }
        }
    }, HEARTBEAT_INTERVAL_MS, HEARTBEAT_INTERVAL_MS, TimeUnit.MILLISECONDS)
}

onLoad {
    if (!SERVICE_ENABLED) {
        println("[RegionStream] Service is disabled in ${configFile.name}.")
        return@onLoad
    }
    if (getSnapshotService() != null) {
        startStreamService()
    } else {
        println("[RegionStream] Waiting for FoliaRegionTpsExport to finish enabling...")
        bootTask = server.asyncScheduler.runAtFixedRate(plugin, { task ->
            if (getSnapshotService() != null) {
                task.cancel()
                bootTask = null
                startStreamService()
            }
        }, 250L, 250L, TimeUnit.MILLISECONDS)
    }
}

onUnload {
    bootTask?.cancel()
    heartbeatTask?.cancel()
    synchronized(samplerLock) {
        samplerTask?.cancel()
        samplerTask = null
    }
    runCatching { serverSocket?.close() }
    allSessions.toList().forEach { it.close("Script unloaded/reloaded") }
    authorizedRconSenders.clear()
    prevWorkerCpuNs.clear()
    unregisterExclusiveCommand()
    println("[RegionStream] Service and exclusive command unloaded safely.")
}
