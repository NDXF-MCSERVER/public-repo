# Paper/Folia test kts script to enable nagle again

**Please notice this script is for test only.**

**If you want to use it, use on your own risk, it may not work or make anything more bad.**


Simulation a weak network player(on test serverside)


```
tc qdisc add dev eth0 root handle 1: prio bands 3 priomap 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0
tc qdisc add dev eth0 parent 1:2 handle 20: htb default 1
tc class add dev eth0 parent 20: classid 20:1 htb rate 3mbit ceil 5mbit burst 16k cburst 16k
tc qdisc add dev eth0 parent 20:1 handle 30: netem delay 100ms 20ms 25% distribution normal loss 3% limit 200
tc filter add dev eth0 protocol ip parent 1:0 prio 1 u32 match ip sport 25565 0xffff flowid 1:2
tc filter add dev eth0 protocol ipv6 parent 1:0 prio 2 u32 match ip6 sport 25565 0xffff flowid 1:2
```

**We make no guarantees regarding the rigor of this rapid test.** 

Test result:

Enable use-native-transport: true, use sysctl tcp tuning in ~/sysctl

- elytra + firerocket fly

moonrise+nodelay: 1017 moonrise+nagle: 381 

firerocket will not be respond in moonrise+nodelay after use it ~4 times. Slowly fly or stop can use it again

- nether portal + creative mode

moonrise+nodelay: 2 time/597 moonrise+nagle: any times/308

moonrise+nodelay+OS default no sysctl: 1 time / 17433  then the second time disconnect from server 


----

## Other tests:

Join a new normal world, stading near a nether portal, midnight, after chunks load

Use command

```
pb=0; ps=0; while true; do
  read b s <<< $(ss -ti '( sport = :25565 )' | awk '{for(i=1;i<=NF;i++){if($i~/^bytes_sent:/){sub(/bytes_sent:/,"",$i);b+=$i} if($i~/^data_segs_out:/){sub(/data_segs_out:/,"",$i);s+=$i}}} END{print b+0, s+0}');   if [ $pb -gt 0 ]; then     pps=$((s - ps)); bps=$((b - pb));     awk -v p=$pps -v b=$bps 'BEGIN{printf "PPS: %-5d | SPEED: %-7.1f KB/s (%.2f Mbps) | Frame Length AVG: %d B\n", p, b/1024, b*8/1e6, (p>0?b/p:0)}';   fi;   pb=$b; ps=$s; sleep 1; done
```

Result:

Not enable

```
PPS: 25    | SPEED: 4.2     KB/s (0.03 Mbps) | Frame Length AVG: 171 B
PPS: 23    | SPEED: 3.8     KB/s (0.03 Mbps) | Frame Length AVG: 169 B
PPS: 22    | SPEED: 4.0     KB/s (0.03 Mbps) | Frame Length AVG: 184 B
PPS: 25    | SPEED: 4.3     KB/s (0.03 Mbps) | Frame Length AVG: 174 B
PPS: 22    | SPEED: 3.7     KB/s (0.03 Mbps) | Frame Length AVG: 173 B
PPS: 21    | SPEED: 3.9     KB/s (0.03 Mbps) | Frame Length AVG: 191 B
PPS: 23    | SPEED: 4.1     KB/s (0.03 Mbps) | Frame Length AVG: 180 B
PPS: 21    | SPEED: 3.7     KB/s (0.03 Mbps) | Frame Length AVG: 182 B
```

Enable

```
PPS: 9     | SPEED: 3.9     KB/s (0.03 Mbps) | Frame Length AVG: 442 B
PPS: 8     | SPEED: 3.3     KB/s (0.03 Mbps) | Frame Length AVG: 425 B
PPS: 9     | SPEED: 3.9     KB/s (0.03 Mbps) | Frame Length AVG: 442 B
PPS: 9     | SPEED: 3.3     KB/s (0.03 Mbps) | Frame Length AVG: 370 B
PPS: 8     | SPEED: 3.4     KB/s (0.03 Mbps) | Frame Length AVG: 432 B
PPS: 8     | SPEED: 3.6     KB/s (0.03 Mbps) | Frame Length AVG: 454 B
PPS: 9     | SPEED: 4.2     KB/s (0.03 Mbps) | Frame Length AVG: 476 B
PPS: 7     | SPEED: 4.2     KB/s (0.03 Mbps) | Frame Length AVG: 614 B
```


