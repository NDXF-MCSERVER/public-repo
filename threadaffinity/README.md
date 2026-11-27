# Minecraft Server Thread CPU Affinity Plugin

# WARNING: TESTED ONLY ON MY COMPUTER!

## Environment Requirements (Required)
- **OS**: Linux (x86_64 / aarch64 with `/proc` filesystem mounted)
- **Java**: Java 25 or newer (JDK 25+)
- **Core**: Paper, Purpur, Folia, Luminol, Lophine (MC 1.21+ and future versions)
- **JVM Flag (Mandatory)**: You **must** add `--enable-native-access=ALL-UNNAMED` to your startup flags so the plugin can invoke `sched_setaffinity` via Java FFM without throwing `IllegalCallerException`.

## Source Code
**Use zip file or decompile the jar!**

## Build
To build it, please use a complete server dir as dependency. Please change the dir to your environment in build.sh


## License

Zero-Clause BSD

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted.

THE SOFTWARE IS PROVIDED “AS IS” AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.

## Config Example
```

# MODE | FULL_JAVA_THREAD_NAME_REGEX | TARGET_CPUS
POOL|.*|0-7
PIN|^Folia Region Scheduler Thread #[0-9]+$|17,16,15,14,13,12,11,10,9,8
POOL|^Server thread$|0-7
POOL|^Netty Epoll IO.*|1,3,5,7
POOL|^Folia Async Scheduler Thread.*|0-7

```

## Other Resouces
### A script to view all server threads allow grep with $1 arg such format as "Server|Region|Netty" and other regex format

```
#!/bin/bash
PID=$(pgrep -u REPLACEITWITHYOURUSER -x java)
[ -z "$PID" ] && echo "ERROR: mcserver Java process not found." && exit 1

JCMD="/opt/jdk-25/bin/jcmd"
FILTER="${1:-.}"

declare -A PSR_MAP
while read -r tid psr; do
    PSR_MAP[$tid]=$psr
done < <(ps -L -p $PID -o tid=,psr=)

{
    $JCMD $PID Thread.print 2>/dev/null | grep -E '^".*\[[0-9]+\]' | while read -r line; do
        NAME=$(echo "$line" | cut -d'"' -f2)
        TID=$(echo "$line" | sed -n 's/.*\[\([0-9]\+\)\].*/\1/p')
        MASK=$(awk '/Cpus_allowed_list/{print $2}' /proc/$PID/task/$TID/status 2>/dev/null)
        CUR=${PSR_MAP[$TID]:-"?"}
        echo "${NAME}|${TID}|${MASK:-?}|CPU ${CUR}"
    done | grep -E "$FILTER"
} | awk -F'|' '
BEGIN {
    h[1] = "THREAD_NAME"; h[2] = "TID"; h[3] = "ALLOW_CPU"; h[4] = "CURR_CPU";
    for (i=1; i<=4; i++) max[i] = length(h[i]);
}
{
    rows[NR,1]=$1; rows[NR,2]=$2; rows[NR,3]=$3; rows[NR,4]=$4;
    for (i=1; i<=4; i++) if (length($i) > max[i]) max[i] = length($i);
}
END {
    fmt = sprintf("%%-%ds | %%-%ds | %%-%ds | %%-%ds\n", max[1], max[2], max[3], max[4]);
    printf fmt, h[1], h[2], h[3], h[4];
    for (i=1; i<=4; i++) {
        sep[i] = "";
        for (j=1; j<=max[i]; j++) sep[i] = sep[i] "-";
    }
    printf "%s-+-%s-+-%s-+-%s\n", sep[1], sep[2], sep[3], sep[4];
    for (r=1; r<=NR; r++) {
        printf fmt, rows[r,1], rows[r,2], rows[r,3], rows[r,4];
    }
}'
```