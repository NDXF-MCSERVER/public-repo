# LibUHCE - Universal Hierarchical Configuration Editor for Minecraft Plugins


License

Zero-Clause BSD

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted.
THE SOFTWARE IS PROVIDED “AS IS” AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.# 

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


----

# User manual(Generated by AI)

## `libuhce` Interactive Configuration Terminal — User Guide

Once you enter configuration mode via a host plugin command (for example, `/mymobs config`), your chat input and tab-completion tree switch to a **Junos-style interactive configuration terminal**.

> **Input tip**: Inside configuration mode, sending plain text (such as `set ...`) is equivalent to running a slash command (such as `/set ...`). Using `/` is recommended for real-time multi-level Brigadier tab completion.
---

## 1. Prompt & Basic Rules

- **Prompt**: Displays your current path scope, such as `[edit /]` (root) or `[edit /mobs/zombie_king]` (nested).
- **Numeric anchors**: If a section has an anchor marker like `#1` or `#2`, you can use it as shorthand in paths (for example, `show #2` or `edit #2 zombie_king`).
- **Quoted strings**: Wrap values containing spaces or special characters (such as `|`, `[`, or `]`) in double quotes, for example `"Zombie King"`.
- **Paging (`--More--`)**: Outputs longer than 14 lines pause with `--More--`:
  - Send any text or space to advance to the next page.
  - Send `q` or `quit` to stop paging.

---

## 2. Navigation Commands (`edit` / `up` / `top`)

| Command | Description | Examples |
| :--- | :--- | :--- |
| `edit <path>` | Move into a container, dynamic map entry, or `@PK` list item. | `edit mobs zombie_king` <br> `edit drops diamond_sword` |
| `up` / `up <N>` | Move up 1 level (or `N` levels) toward the root. | `up` <br> `up 2` |
| `top` | Return to the root scope `[edit /]`. | `top` |
| `top <command>` | Run a command from the root scope **without changing your current cursor**. | `top show` <br> `top set settings enabled false` |

---

## 3. Inspection & Pipelines (`show`)

`show` renders the current or target scope as a block tree and supports `|` pipeline filters and formatters.

### 3.1 Basic Inspection

- `show`: Display the configuration tree at the current scope (optional defaults appear in gray as `(default)`; missing required fields appear in red as `<REQUIRED>`).
- `show <path>`: Display a specific path or anchor (for example, `show #1` or `show mobs zombie_king`).

### 3.2 Pipeline Modifiers (`|`)

| Pipeline | Description | Examples |
| :--- | :--- | :--- |
| `\| compare` | Compare uncommitted candidate changes against the last committed baseline (`baseline 0`); `-` in red is old, `+` in green is new. | `top show \| compare` |
| `\| display detail` | Show type constraints, ranges, `@PK` markers, and required flags. | `show \| display detail` |
| `\| display set` | Export the tree as replayable `set ...` commands. | `top show \| display set` |
| `\| display yaml` | Preview the node in YAML. | `show \| display yaml` |
| `\| display json` | Preview the node in JSON. | `show \| display json` |
| `\| match <regex>` | Keep only lines matching the pattern (composable). | `top show \| match health` |
| `\| except <regex>` | Drop lines matching the pattern. | `top show \| except default` |
| `\| count` | Count the total number of output lines. | `top show \| display set \| count` |

---

## 4. Editing Commands

Edits stay in an in-memory candidate tree until `commit` validates and applies them.

### 4.1 Set & Merge (`set`)

- **Scalar fields**: `set <path> <value>`
  ```text
  set health 800.0
  set display-name "Shadow Lord"
  set icon NETHERITE_SWORD
  ```
- **Dynamic map keys or `@PK` list items**:
  ```text
  set mobs skeleton_archer
  set mobs skeleton_archer drops bow
  ```
- **Scalar lists (`[ a b c ]`) — Add & Merge (deduplicated)**:
  - Single values or `[ ... ]` lists are merged into the existing list without wiping existing items (duplicates are skipped):
  ```text
  set tags boss
  set tags [ elite "fire immune" ]
  ```

### 4.2 Delete (`delete`)

- **Fields, map entries, or `@PK` list items**:
  ```text
  delete mobs zombie_king health
  delete mobs skeleton_archer
  delete drops bow
  ```
- **Specific items from a scalar list (set intersection removal)**:
  ```text
  delete tags boss
  delete tags [ boss undead ]
  ```
- **Reset/rebuild a scalar list**: Delete the list field itself first, then `set` it again:
  ```text
  delete tags
  set tags [ brand_new_tag ]
  ```

### 4.3 Reorder, Copy, Rename, Replace & Load

| Command | Description | Examples |
| :--- | :--- | :--- |
| `insert <item> before\|after <target>` | Insert an entry before or after a target in a dynamic map or list. | `insert mini_boss after zombie_king` |
| `copy <src> to <dst>` | Deep-clone a map entry or `@PK` list item (updates `@PK`). | `copy zombie_king to zombie_emperor` |
| `rename <old> to <new>` | Rename a map key or `@PK` primary key in place. | `rename zombie_king to undead_king` |
| `replace <pattern> with <replacement>` | Replace substrings across scalar strings in scope (atomic rollback on invalid values). | `replace "Zombie" with "Ghoul"` |
| `load merge\|override\|replace <text>` | Import YAML/JSON text into the current scope. | `load merge "{health: 1500.0}"` |

---

## 5. Transactions, Rollback & Exit

| Command | Description |
| :--- | :--- |
| `commit` | **Two-stage commit**: (1) validates the full tree against the Schema template (`Template validation failed` on error), then (2) calls the host plugin's backend commit handler (`Commit complete` on success, `Commit failed: ...` on rejection). |
| `rollback` / `rollback 0` | Discard uncommitted candidate edits and revert to the last committed `baseline 0`. |
| `rollback <N>` | Load revision `N` (for example, `rollback 1`) from the history provider into the candidate tree; inspect with `top show \| compare`, then `commit`. |
| `run <command>` | Execute a normal server command without leaving the terminal (for example, `run /say Reloading mob config`). |
| `exit` / `quit` | Leave the terminal and restore normal chat and Brigadier completions (**uncommitted changes are discarded**). |

---

## 6. End-to-End Workflow Example

```text
# 1. Enter configuration mode (provided by the host plugin)
/mymobs config

# 2. Inspect and focus a mob entry
/top show
/edit mobs zombie_king

# 3. Update fields and merge tags
/set health 1200
/set icon NETHERITE_HELMET
/set tags [ elite armored ]

# 4. Review diff before committing
/top show | compare

# 5. Commit and exit
/commit
/exit
```
