# Folia RegionTPS main plugin

A Plugin allow you to view all region TPS in folia 

Source in NAME-src.zip with NAME.jar, no git repo published

**Sometimes we may forget to upload source code package, decompile the plugin jar instead**

**We do not obfuscate the jar file, so the jar file is the source file**

To build it, please use a complete server dir as dependency. Please change the dir to your environment in build.sh

**Command**

/regiontps - Output all Folia region information

/regiontps save <NAME.json> -  Export file to plugins/FoliaRegionTpsExport/

From ver 1.0.5+ add new feature

**Output Format**

/regiontps - standard

/regiontps terse - output brief region list

/regiontps detail - add detail: entities count top 10 for per regions

/regiontps extensive - add detail: entities count all for per regions

| section SECTIONNAME -  (such ad section EntityCount,PlayerList) output only section

| section SECTIONNAME head N - output only section and limit entities count only top N

| display text - normal plain text

| display json - use json format

| display tellraw  - normal plain text but with tellraw hover_event for list 


**Display Single Region**

/regiontps #ID OTHER-ARGS 

such as  /regiontps #10  or /regiontps #10 extensive |  display tellraw

**String Match**

| match OPTIONS "REGEX"

OPTIONS 

-i case insensitive

-o output only match value

-v exclude

Allow multiple option such as -iv and no option

REGEX use POSIX ERE（same as egrep）


**Region Condition Selection**

/regiontps query "COND"

COND FORMAT

OPERATOR `== > < >= <=`

LOGICAL  `and` `or` `not`

In PlayerList  and Entities `==` is present in list

Example:

```
"PlayerList == testplayer1 and count.minecraft:villager < 100" 
"Entities == minecraft:pig" 
"tps.15s < 11.5 and count.minecraft:villager > 100" 
"Entities == minecraft:pig and not Entities == minecraft:bee"
```

**We may use AI to maintaince and migrate code while API change**


License

Zero-Clause BSD

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted.
THE SOFTWARE IS PROVIDED “AS IS” AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.# 