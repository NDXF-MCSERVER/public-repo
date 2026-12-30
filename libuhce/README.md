# LibUHCE - Universal Hierarchical Configuration Editor for Minecraft Plugins


## Develop manual 

Declare `libuhce` as a required server dependency in your `paper-plugin.yml`:

```yaml
dependencies:
  server:
    libuhce:
      load: BEFORE
      required: true
```

Define a template
Template format:

| Directive / Syntax | Description | Example |
| :--- | :--- | :--- |
| `$format: yaml \| json` | **Required.** Declares the serialization format of the target configuration buffer. | `$format: yaml` |
| `#1`, `#2`, ... | Numeric anchor comment on static object keys for shorthand navigation (`show #1`, `set #1 ...`). | `#1` <br> `settings:` |
| `$$REGEX(<pattern>)` | Defines a dynamic map key validated against the given regular expression. | `$$REGEX(^[a-z0-9_]+$):` |
| `@PK` | Marks a scalar field inside an object list element as the unique primary key for addressing and duplicate checks. | `item-id: $$STR(1..32) @PK` |
| `= <default>` | Makes a scalar field optional with a fallback default value. **Omitting `=` makes the field required.** | `health: $$DOUBLE(1.0..100000.0) = 100.0` |

- **Primitives & Strings**
  - `$$BOOL`
  - `$$INT` / `$$INT(min..max)`
  - `$$LONG` / `$$LONG(min..max)`
  - `$$DOUBLE` / `$$DOUBLE(min..max)`
  - `$$STR` / `$$STR(minLen..maxLen)`
  - `$$REGEX(pattern)`
- **Enums & Bukkit / Paper Registries** *(automatically populate client tab-completion)*
  - `$$ENUM(VALUE_A, VALUE_B, ...)`
  - `$$MATERIAL` / `$$MATERIAL(ITEM)` / `$$MATERIAL(BLOCK)`
  - `$$ENTITY_TYPE`
  - `$$SOUND`
  - `$$PARTICLE`
  - `$$WORLD`
  - `$$ENCHANTMENT`
  - `$$POTION_EFFECT`
  - `$$BIOME`
  - `$$ATTRIBUTE`


  Template Example

```yaml
$format: yaml

#1
settings:
  enabled: $$BOOL = true
  max-active-mobs: $$INT(1..500) = 50
  announce-motd: $$STR(1..64) = "Boss wave incoming"

#2
mobs:
  $$REGEX(^[a-z0-9_]+$):
    display-name: $$STR = "Unnamed Mob"
    health: $$DOUBLE(1.0..100000.0) = 100.0
    icon: $$MATERIAL(ITEM) = ZOMBIE_HEAD
    tags:
      - $$STR(1..32)
    drops:
      - item-id: $$STR(1..32) @PK
        chance: $$DOUBLE(0.0..1.0) = 0.5
        amount: $$INT(1..64) = 1
```


Service Integration (`UhceService`)

Retrieve `UhceService` via the Bukkit `ServicesManager`:

```java
import local.ndxf.plugin.libuhce.UhceService;
import org.bukkit.Bukkit;

UhceService uhce = Bukkit.getServicesManager().load(UhceService.class);
```

Interactive Terminal Mode (`connect`)

Takes over the player's chat input and Brigadier command completion tree until the player runs `exit` / `quit` or disconnects. Input `CharBuffer` contents are zero-wiped immediately after initial decoding.

```java
import java.nio.CharBuffer;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.util.Set;

CharBuffer targetBuf = CharBuffer.wrap(Files.readString(configPath, StandardCharsets.UTF_8));
CharBuffer templateBuf = CharBuffer.wrap(Files.readString(templatePath, StandardCharsets.UTF_8));

uhce.connect(
    player,
    "myplugin:mobs",                  // 1. Entry identifier for tracking/locking
    targetBuf,                        // 2. Target configuration CharBuffer
    templateBuf,                      // 3. Schema template CharBuffer
    this::handleCommit,               // 4. CommitHandler callback
    historyProvider,                  // 5. Optional HistoryProvider (nullable)
    sessionListener,                  // 6. Optional SessionListener (nullable)
    Set.of("myplugin config")         // 7. Command prefixes blocked inside `run`
).exceptionally(err -> {
    player.sendMessage("Failed to enter configuration mode: " + err.getCause().getMessage());
    return null;
});
```

Single-Line Batch Mode (`executeBatch`)

Executes a semicolon-separated statement script asynchronously without acquiring an interactive player session lock.

```java
uhce.executeBatch(
    targetBuf,
    templateBuf,
    "set mobs zombie_king health 1200; set mobs zombie_king tags [ boss elite ]; commit;",
    this::handleCommit
).thenAccept(result -> {
    sender.sendMessage((result.ok() ? "[OK] " : "[ERR] ") + result.message());
});
```

---

Callbacks & Extension Hooks

Commit & Backend Validation (`CommitHandler`)

When a user executes `commit`, `libuhce` performs **full-tree Schema validation first**. Only if Schema validation passes is `CommitHandler#onCommit` invoked with the serialized `CharBuffer`.

- Returning `CommitHandler.Result.success()` (or `CommitHandler.Result.success("custom message")`) promotes the working tree to `baseline 0` and displays `Commit complete`.
- Returning `CommitHandler.Result.failure("reason")` aborts the commit, preserves dirty state, and displays `Commit failed: reason`.

```java
import local.ndxf.plugin.libuhce.CommitHandler;

private CommitHandler.Result handleCommit(CharBuffer validatedBuffer) {
    try {
        String serialized = validatedBuffer.toString();
        // Optional: perform cross-field or domain-specific validation here
        Files.writeString(configPath, serialized, StandardCharsets.UTF_8);
        reloadPluginConfig();
        return CommitHandler.Result.success("Reloaded mobs.yml");
    } catch (Exception e) {
        return CommitHandler.Result.failure("Disk write error: " + e.getMessage());
    }
}
```

 Revision History (`HistoryProvider`)

Implement `HistoryProvider` to enable `rollback 1..N` (`rollback` / `rollback 0` always reverts to the last committed `baseline 0`).

```java
import local.ndxf.plugin.libuhce.HistoryProvider;

HistoryProvider historyProvider = new HistoryProvider() {
    @Override
    public CharBuffer loadRevision(int index) {
        // index = 1 is the most recent backup snapshot; return null if unavailable
        String snapshot = backupStore.load(index);
        return snapshot != null ? CharBuffer.wrap(snapshot) : null;
    }

    @Override
    public List<Integer> availableRevisions() {
        // Returned indices are exposed in client tab-completion for `rollback`
        return List.of(1, 2, 3);
    }
};
```

Session Lifecycle & Locking (`SessionListener`)

Use `SessionListener` to enforce single-editor locks, audit changes, or synchronize external plugin state.

```java
import local.ndxf.plugin.libuhce.SessionListener;

SessionListener sessionListener = new SessionListener() {
    @Override
    public void onConnected(SessionView session) {
        // Player entered interactive mode
    }

    @Override
    public void onStateChanged(SessionView session, StateEvent event) {
        // StateEvent: DIRTY_MARKED, COMMITTED, ROLLED_BACK
    }

    @Override
    public void onDisconnected(SessionView session, DisconnectReason reason) {
        // DisconnectReason: EXPLICIT_EXIT, PLAYER_QUIT, SERVER_SHUTDOWN, KICKED
    }
};
```

Custom Type Registration (`SchemaTypes`)

Register domain-specific validators that can be referenced in templates as `$$CUSTOM(NPC_ID)` or `$$NPC_ID`.

```java
import local.ndxf.plugin.libuhce.SchemaTypes;

uhce.schemaTypes().register("NPC_ID", arg -> new SchemaTypes.Validator() {
    @Override
    public Object parseAndValidate(Object raw) {
        String id = String.valueOf(raw);
        if (!npcRegistry.contains(id)) {
            throw new IllegalArgumentException("Unknown NPC ID: " + id);
        }
        return id;
    }

    @Override
    public List<String> suggestions() {
        // Automatically injected into client tab-completion
        return npcRegistry.getAllIds();
    }
});
```



Session Query API

`UhceService` exposes thread-safe inspection methods for coordinating with chat listeners, hotkeys, or administrative commands:

- `boolean isConnected(UUID playerId)` — Returns `true` if the player currently holds an active terminal session.
- `Optional<SessionListener.SessionView> getSession(UUID playerId)` — Returns metadata (`entryId`, `dirty`, `cursorPath`, `connectedAtMillis`) for an active session.
- `List<SessionListener.SessionView> getActiveSessions()` — Lists all active terminal sessions across the server.

