# Per worlds inventory plugin for Folia from 26.2

# COMPLETELY NEW! 
# NO RELATED WITH ANY OTHER SIMILAR PLUGINS, RE-VERSION FROM 1.0.1

**USE AT YOUR OWN RISK**

**Use AI for code, human work for test, no obligation to continue maintenance.**

**Whether to continue maintenance depends on time and cost.**


Source in NAME.zip with NAME.jar, no git repo published

To build it, please use a complete server dir as dependency. Please change the dir to your environment in build.sh


Require Java 25 and Worlds plugin 4.4 and above

Feature:
 - Per world inventory management
 - Spawn point management over world group like sub servers
 - Split gamemode inventory management
 - Support Placeholder-api and permissions like PWI

Spawn point scope: group+world_namespace

**Changelog**

1.0.1: Initial release, full rewrite. HAVE BUGS, USE 1.0.3 INSTEAD

1.0.3: Fix worldsinv-state-writer thread, let it start when server start, to get affinity. Use EntityAddToWorldEvent to detect player teleport cross world.

1.0.5: Remove most of poll and useless listener such as move, only trace final state


## Command

`/worldsinv group addworld group world` Add world to group

`/worldsinv group removeworld group world` From group remove world

`/worldsinv group create` Create new group

`/worldsinv group delete` Delete exist  group

`/worldsinv group gamemode group mode` Select group gamemode for gamemode override 

`/worldsinv group gamemode_override group on/off ` Enable or disable group gamemode 

`/worldsinv group spawnpoint player group:world_ns clear` Clear spawnpoint add by /spawnpoint(also clear that in player nbt), allow \*

`/worldsinv group list` List all groups

`/worldsinv group info group` List all worlds in group


Permissions:

Admin command permission control see paper-plugin yml

User bypass permisson

`worldsinv.bypass.world` - same as PWI `perworldinventory.bypass.world` Users that have this will keep their inventory when changing worlds

`worldsinv.bypass.gamemode` - same as PWI `perworldinventory.bypass.enforcegamemode`  Users with this permission will not have their gamemode changed if gamemode-override is enabled

`worldsinv.bypass.splitinv` - same as PWI `perworldinventory.bypass.gamemode` Users that have this will keep their inventory when changing gamemode

Global options:

`default_group_per_world` Auto group ungroup worlds using world_namespace

`auto_add_to_default` Auto group ungroup worlds to group default

Notice:`default_group_per_world` `auto_add_to_default`  can not be true same time, if all true, then plugin will run as both options is false

`preload_respawn_chunk_during_death_screen` Preload respawn chunk when death screen(if folia chunk unload time less than 10s, it will be 10s, or it will be chunk unload time)

`gamemode_override` Global gamemode override switch(only global true and group true will enable this group gamemode override)


## Placeholder API

`%worldsinv_bypass%` - Return player's bypass permission, a interger from 0-7,

 While player have the permission, follow below table, with both permission plus them together.

`worldsinv.bypass.world` = 4

`worldsinv.bypass.gamemode` = 2

`worldsinv.bypass.splitinv` = 1



## License

Zero-Clause BSD

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted.

THE SOFTWARE IS PROVIDED “AS IS” AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.




