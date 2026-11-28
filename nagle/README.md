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