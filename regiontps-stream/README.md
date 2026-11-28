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
## How to use debug tool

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
