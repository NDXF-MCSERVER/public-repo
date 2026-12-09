# Plugin PoolPrewarm

**DO NOT USE IT UNLESS YOU KNOW WHAT YOU ARE DOING**

**ONLY WORK ON LINUX**

**JAVA 25 AND FFM ENABLE REQUIRED**

**REQUIRED PLUGIN THREADAFFINITY!!!**

Refer to "Minecraft Server Performance Tuning" document section 5.7 for more details.

https://gitlab.com/ndxf/public-repo/-/blob/main/mcserver-perf-t-1.0-20261129.md?ref_type=heads#57-dynamic-pool-pre-warming-and-thread-factory

Example config:

```
sync_target:
  plugin: "ThreadAffinity"
  method: "applyAffinityRules"

factory_sync_delay_ms: 100

classes: []

executors:
  paper_mcutil_async:
    target: "io.papermc.paper.util.MCUtil#ASYNC_EXECUTOR"
    threads: 0
    hold_ms: 50
    depth: 0
    wrap_factory: true

  nms_command_builder:
    target: "net.minecraft.commands.Commands#COMMAND_SENDING_POOL"
    threads: 2
    hold_ms: 50
    depth: 0
    wrap_factory: true
```


License

Zero-Clause BSD

Permission to use, copy, modify, and/or distribute this software for any purpose with or without fee is hereby granted.
THE SOFTWARE IS PROVIDED “AS IS” AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT, INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR PERFORMANCE OF THIS SOFTWARE.# 