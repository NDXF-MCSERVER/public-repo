# Folia RegionTPS Sub-plugin Stream RCON 

**YOU MUST INSTALL REGIONTPS PLUGIN FIRST, GO BACK PARENT DIR AND SEE REGIONTPS**

Current test only in folia for minecraft 26.2.

Required: Kite-1.7.1 or above

## Usage: 

Put  main.kite.kts and config.yml into $serverbase/plugins/Kite/scripts/regiontps-stream and restart your server, then it will create a config file.

Stop your server and edit config, then start your server to use.

A debug client python script included, only works on linux, use `./debugclient.py -p password`  with default 127.0.0.1:25585

**Requires an additional TCP port (configured in the config file) to enable stream debug.**


----
# How to use debug tool


## 1. Chunk Tag (`TAG`) & Map Icon Classification Criteria

When scanning loaded chunks within a single Region, the server performs a single-pass classification (< 5ms) in the following priority order: **Anomaly Hotspots -> Building Density -> Natural Terrain Fallback**.

### 1. Artificial & Performance Hotspot Tags (High Priority)

| TAG     | Map Icon (`Zoom 2`) | Meaning                                                      | Trigger Threshold (Evaluated in Order; First Match Wins)     | Common Scenarios                                             |
| :------ | :------------------ | :----------------------------------------------------------- | :----------------------------------------------------------- | :----------------------------------------------------------- |
| **`P`** | `⁂` (Red)           | **Pile / Overflow**<br>Item / XP Orb Accumulation            | Total `ITEM` or `EXPERIENCE_ORB` count in the chunk **≥ 40** | Laggy sand dupers, overflowing auto-farm hoppers, mob farms failing to destroy drops |
| **`R`** | `⚡` (Red)           | **Redstone / Spawner**<br>Redstone / Sensor / Spawner Cluster | Combined count of `COMPARATOR`, `DAYLIGHT` detector, `SCULK` sensor/catalyst/shrieker, `SPAWNER`, `DISPENSER`, `HOPPER`, `CRAFTER`, moving `PISTON`, and `COMMAND_BLOCK` **≥ 24** | High-frequency redstone clocks, massive automated redstone contraptions, multi-spawner dungeons |
| **`H`** | `❖` (Yellow)        | **Hopper / Storage**<br>Hopper & Large Storage Cluster       | Combined count of `HOPPER`, `CHEST`, `BARREL`, and `SHULKER` box **≥ 20** | Mega storage sorters, large furnace arrays                   |
| **`F`** | `ᴥ` (Red)           | **Farm / Mob**<br>High-Density Mob Farm / Spawning Area      | Total living non-player entities (`LivingEntity`) **≥ 35**   | Dense livestock farms, mob farm collection points with unkilled mobs (entity collision overload) |
| **`B`** | `⌂` (Yellow)        | **Build**<br>Standard Player Base                            | None of the above thresholds exceeded, but total `TileEntity` count in the chunk **≥ 6** | Standard player bases (a mix of chests, furnaces, crafting tables, item frames, signs, etc.) |

### 2. Natural Terrain Tags (When No Dense Artificial Structures Exist)

| TAG     | Map Icon (`Zoom 2`) | Meaning             | Trigger Condition                                            |
| :------ | :------------------ | :------------------ | :----------------------------------------------------------- |
| **`W`** | `≈` (Blue)          | **Water**           | Highest surface block contains `WATER`/`KELP`, or biome is Ocean/River |
| **`L`** | `♨` (Red)           | **Lava / Nether**   | Highest surface block contains `LAVA`/`NETHERRACK`/`BASALT`  |
| **`I`** | `❄` (Cyan)          | **Ice / Snow**      | Highest surface block contains `SNOW`/`ICE`, or biome is Snowy Plains/Frozen Ocean |
| **`S`** | `▒` (Yellow)        | **Sand / Badlands** | Highest surface block contains `SAND`/`TERRACOTTA`, or biome is Desert/Badlands |
| **`M`** | `▲` (White)         | **Mountain**        | Highest surface block is Stone/Deepslate, or surface elevation **Y > 115** |
| **`E`** | `✦` (Cyan)          | **End**             | Highest surface block contains `END_STONE`, or located in an End biome |
| **`G`** | `░` (Green)         | **Grass / Land**    | All other regular land (highlighted in bright green when `Y > 85` to indicate high-altitude hills) |

---

## 2. Composite Load Score (`SCORE`) Formula

When sorted by **`TOP▼`** (default) in the `CHUNK` view, chunks are ordered descendingly using the following composite load formula:

$$\text{Score} = \text{ENT (Total Entities)} + 2 \times \text{TILE (Total Tile Entities)}$$

* **Design Rationale**: On Folia / Paper servers, tile entities with inventory-scanning logic (e.g., hoppers, furnaces, observers) generally incur higher per-tick overhead than stationary entities. Assigning a `2x` weight ensures primary lag sources appear at the top of the list.

---

## 3. Terminal Color Threshold Alerts

* **Worker Thread Load (`W0` ~ `Wn`)**:
  * **Green**: `< 50%` (Healthy)
  * **Yellow**: `50% ~ 80%` (Moderate-to-high load, monitor closely)
  * **Red**: `≥ 80%` (Single core nearing saturation, may cause TPS drops in this Region)
  * *Note: `W0` idling at `0.5% ~ 1.5%` is normal, as Folia's Global Region (time, weather, global tasks) is pinned to thread 0 for heartbeat ticks.*
* **Global / Region TPS**:
  * **Green**: `≥ 18.0` | **Yellow**: `15.0 ~ 17.9` | **Red**: `< 15.0`

---

## 4. Hotkeys & Mouse Controls Cheat Sheet

### 1. Startup Arguments

```bash
python3 folia_htop.py -h 127.0.0.1:25585 -p <your_RCON_password>
```

### 2. Global Region List View (Home)

* **`↑` / `↓` / Mouse Wheel / Single Click Row**: Move selection highlight.
* **`←` / `→` / `h` / `l`**: Pan horizontally to view long lines.
* **`O`**: Open RCON command execution output.
* **`E`**: Open Region split/merge logs.
* **`F2`**: Cycle global collection precision (`NONE` lightweight / `DETAIL` top 10 entities / `EXTENSIVE` all entities).
* **`F3` / `F4`**: Search highlight / Keyword filter.
* **`F5`**: Conditional search.
* **Click Column Header / `F6` / `I`**: Sort and toggle ascending/descending order by `RID`, `WRK`, `TPS`, `MSPT`, `ENT`, `PLR`, or `CHK`.
* **`F7` / Double Click Row**: Drill down into the Region detail view (automatically enables single-region chunk scanning).
* **`F8`**: Return to Home view.
* **`F9`**: Send an RCON admin command.
* **`F10` / `q`**: Exit the monitoring tool.

### 3. Single Region Detail View (Drilled Down)

* **`Tab` / `M`**: Cycle through the four sub-views: **`ENTITY` (Full Entity Stats)** -> **`PLAYERS` (Player List)** -> **`MAP` (2D Color Map)** -> **`CHUNK` (Per-Chunk Stats)**.
* **`ESC` / `F8`**: Instantly return to the Global Region list and automatically disable chunk scanning to free server overhead.
* **`MAP` Controls**:
  * **`+` / `-` / Mouse Wheel**: 3 zoom levels (`Zoom 1` overview mini-map / `Zoom 2` standard grid / `Zoom 3` `5×2` numeric zoom).
  * **Arrow Keys / Click Map Tile**: Move the crosshair; the bottom bar dynamically calculates and displays the `Chunk(cx,cz) [r.rx.rz]` region file name, `Center` coordinates, and `Box` 16×16 boundaries.
  * **`Enter`**: Jump directly to the `CHUNK` list and highlight the corresponding chunk row.
  * **`T`**: Temporarily exit full-screen, print `/execute in <world> run tp @s <x> <y> <z>` to the terminal, and copy it to the system clipboard.
* **`CHUNK` List Controls**:
  * **Click Green Header / `F6` / `I`**: Real-time sorting by `CHUNK(X,Z)`, `BLOCK`, `TAG`, `ENT`, `TILE`, or `TOP` (ties are locked by coordinates to prevent UI jitter on refresh).
  * **`Enter` / Double Click Row**: Jump directly to the `MAP` view and lock the crosshair onto that chunk.
  * **`T`**: Print and copy the cross-world `/tp` command for the selected chunk.



Main Menu: include Worker load, Global Load and Global stat, you can use search/filter/query and sort by different value, query format same as /regiontps query

![1](1.png)

Use UP or DOWN to scroll cursor to select region, press Enter or 7/F7 to enter region detail

Region detail have 4 views: Entity,Player,Chunk,Map

![2](2.png)

![3](3.png)

![4](4.png)

![5](5.png)

Press enter in chunk and map view to jump to another and auto select the same chunk.


You can use +/- in map view to zoom the TUI map.

![6](6.png)

You can use query to highlight regions in main menu.

![7](7.png)

Press E in anywhere to view region split/merge log (full client side, record when this time client start)

![8](8.png)

----

License

Zero-Clause BSD

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted.

THE SOFTWARE IS PROVIDED “AS IS” AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.
