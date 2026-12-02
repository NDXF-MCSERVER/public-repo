# NDXF Public Release Repo

**Plugins and softwares grouped by directory.**

DIR format: NAME/VERSION/

Use *-SRC.zip if you want to get source code.

Refer to README.md in per dir to view detail.

> **Disclaimer:** Read-only release mirror. Provided "as is" without warranty or technical support.

![1](1.png)

## List
-----

- regiontps: plugin FoliaRegionTPSExport, a tool allow you to see folia regions, per region tps/players/entities and others
- regiontps-stream: kite.kts script regiontps-stream, sub plugin of regiontps, allow you to see folia per region stat and detail snapshot with a python TUI client
- threadaffinity: plugin ThreadAffinity, use java FFM to pin thread affinity, support thread regex, cpu pin or pool
- worldsinv: plugin worldsinv, complete new from folia 26.2 own by us, no old code from legacy upstream, allow you to split inventory/gamemode/spawnpoint by world group
- sysctl: a sysctl config, to allow player connect to server in weak network 
- nagle: kite.kts script nagle, enable tcp nagle on paper/folia, for test, or may be useful for weak network players, **need to work with sysctl config**

## Folia region

![2](region.png)

## Region, worker thread and scheduler

![3](scheduler.png)