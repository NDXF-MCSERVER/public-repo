# Plugin FoliaNice

**WARNING:!! FULLY EXPERIMENTAL, PROVIDE AS IS, USE BY YOUR SELF RISK!!**

**WARNING:!! FULLY EXPERIMENTAL, PROVIDE AS IS, USE BY YOUR SELF RISK!!**

**WARNING:!! FULLY EXPERIMENTAL, PROVIDE AS IS, USE BY YOUR SELF RISK!!**

**REQUIRE JAVA  25 AND JAVA AGENT TO LOAD**

**BOTH JAVA AGENT AND PLUGIN SAME JAR FILE**

May be the first simple CFS with priority for folia EDF scheduler.

Rule: Highest priority +7 Lowest priority normal -7 special -8

Merge rule: ALL is end rule, if not match then next

- "-8" and any is "-8"
- all negative (with or without 0) use the smallest(biggest abs)
- all positive (with or without 0) use the biggest
- positive and negative mixed (with or without 0) use 0 

Override rule:

Chunk position > Specific entity name > Regex entity name

Config:

```
# ==============================================================================
# FoliaNice Configuration (4-bit nice [-8..+7], CFS-over-EDF Scheduler)
# ==============================================================================
# 1. Nice Range [-8 .. +7]:
#    -8      : Lowest priority override (dominates any merge; forces target to -8)
#    -7..-1  : Lower priority (throttled progressively when worker threads saturate)
#     0      : Default priority (standard 20 TPS)
#    +1..+7  : Higher priority (exempt from throttling)
#
# 2. Merge & Override Rules:
#    - Within a chunk: static 'chunk' rule and exact 'fullname' entity rule take
#      strict precedence over any 'regex' entity rule.
#    - Merge algebra: -8 overrides all; opposite signs (+ and -) cancel to 0;
#      same signs or with 0 take the maximum absolute value.
# ==============================================================================

scheduler:
  # Worker busy ratio [0.0..1.0] to escalate shedding water-level (-8 -> -7 -> ... -> -1)
  escalate-busy-ratio: 0.85
  # Worker busy ratio [0.0..1.0] to recover shedding water-level (-1 -> ... -> -8 -> -9)
  recover-busy-ratio: 0.65
  # EMA smoothing factor (0.01..1.0; 1.0 = instant raw ratio)
  ema-alpha: 0.15
  # Minimum interval in milliseconds between water-level step changes
  step-interval-ms: 50.0
  # CFS weight exponential base: weight = 1024 * (base ^ nice)
  weight-base: 1.25
  # Maximum single-tick virtual deadline penalty cap in milliseconds
  max-cap-penalty-ms: 1000.0
  # Interval in ticks for scanning loaded chunks against entity rules
  entity-scan-ticks: 40

# ==============================================================================
# Rules Schema (Strict Validation - No Auto-Guessing):
#   - type: MUST be 'chunk' or 'entity'
#   - For type 'chunk':
#       world: MUST be strict namespace:key (e.g. "minecraft:overworld")
#       x, z : integer chunk coordinates (blockCoord >> 4)
#       nice : integer in [-8..7]
#   - For type 'entity':
#       entity: MUST be strict namespace:key (e.g. "minecraft:player")
#       match : MUST be 'fullname' (exact string) or 'regex' (Java regex)
#       value : string pattern or exact name
#       nice  : integer in [-8..7]
#
# Example templates (copy under 'rules:' to activate):
#
# rules:
#   bot_regex_rule:
#     type: entity
#     entity: "minecraft:player"
#     match: regex
#     value: "^bot_.*"
#     nice: -8
#
#   exact_entity_rule:
#     type: entity
#     entity: "minecraft:zombie"
#     match: fullname
#     value: "IronFarmZombie"
#     nice: -6
#
#   static_chunk_rule:
#     type: chunk
#     world: "minecraft:overworld"
#     x: 0
#     z: 0
#     nice: -8
# ==============================================================================
rules:
  cmd_old1_overworld_14_-35:
    type: chunk
    world: old1:overworld
    x: 14
    z: -35
    nice: -7
  cmd_old1_overworld_14_-36:
    type: chunk
    world: old1:overworld
    x: 14
    z: -36
    nice: 2
  cmd_old1_overworld_13_-36:
    type: chunk
    world: old1:overworld
    x: 13
    z: -36
    nice: 3
  cmd_old1_overworld_bot1:
    type: entity
    entity: minecraft:player
    match: fullname
    value: bot1
    nice: -8
  test:
    type: chunk
    world: world1:overworld
    x: 2
    z: 7
    nice: -8
```


**Command**

Refer to server auto completion.


License

Zero-Clause BSD

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted.
THE SOFTWARE IS PROVIDED “AS IS” AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.#