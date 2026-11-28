#!/usr/bin/env python3
from operator import itemgetter
import argparse
import base64
import curses
import json
import re
import socket
import struct
import sys
import threading
import time
from typing import Any, Dict, List, Optional

TYPE_RESPONSE = 0
TYPE_EXEC_COMMAND = 2
TYPE_AUTH_RESPONSE = 2
TYPE_AUTH = 3
TYPE_EXT_STREAM_SUB = 10
TYPE_EXT_STREAM_DATA = 11
TYPE_EXT_HEARTBEAT_PING = 20
TYPE_EXT_HEARTBEAT_ACK = 21

class ExtendedRconClient:
    def __init__(self, host: str, port: int, password: str):
        self.host = host
        self.port = port
        self.password = password
        self.sock: Optional[socket.socket] = None
        self.send_lock = threading.Lock()
        self.state_lock = threading.Lock()
        self.running = False
        self.connected = False
        self.last_error = ""
        self.latest_snapshot: Dict[str, Any] = {}
        self.last_rcon_reply: str = ""
        self.query_rids_set = set()
        self.req_counter = 100
        self.detail_mode = "NONE"

    def connect(self) -> None:
        s = socket.create_connection((self.host, self.port), timeout=5.0)
        self.sock = s
        self._send_packet(1, TYPE_AUTH, self.password)
        req_id, pkt_type, _ = self._recv_packet()
        if req_id == -1 or pkt_type != TYPE_AUTH_RESPONSE:
            s.close()
            raise PermissionError("RCON authentication failed")
        s.settimeout(None)
        self.connected = True
        self.running = True
        threading.Thread(target=self._recv_loop, daemon=True).start()
        self.set_stream_mode("NONE")

    def _send_packet(self, req_id: int, pkt_type: int, text: str = "") -> None:
        payload = text.encode("utf-8") + b"\x00\x00"
        length = 4 + 4 + len(payload)
        header = struct.pack("<iii", length, req_id, pkt_type)
        with self.send_lock:
            if self.sock:
                self.sock.sendall(header + payload)

    def _fill_buffer(self, min_bytes: int) -> None:
        assert self.sock is not None
        if not hasattr(self, "_rx_buf"):
            self._rx_buf = bytearray()
        while len(self._rx_buf) < min_bytes:
            chunk = self.sock.recv(32768)
            if not chunk:
                raise ConnectionError("Server closed connection (EOF)")
            self._rx_buf.extend(chunk)

    def _recv_packet(self):
        self._fill_buffer(4)
        (length,) = struct.unpack_from("<i", self._rx_buf, 0)
        if length < 10 or length > 16 * 1024 * 1024:
            raise ValueError(f"Invalid packet length: {length}")
        total = 4 + length
        self._fill_buffer(total)
        req_id, pkt_type = struct.unpack_from("<ii", self._rx_buf, 4)
        payload = bytes(self._rx_buf[12 : total - 2]).decode("utf-8", errors="replace")
        del self._rx_buf[:total]
        return req_id, pkt_type, payload

    def _has_complete_frame(self) -> bool:
        buf = getattr(self, "_stream_buf", None)
        if not buf or len(buf) < 4:
            return False
        (length,) = struct.unpack_from("<i", buf, 0)
        return len(buf) >= 4 + length

    def _recv_loop(self) -> None:
        try:
            while self.running and self.sock:
                req_id, pkt_type, payload = self._recv_packet()
                if pkt_type == TYPE_EXT_HEARTBEAT_PING:
                    self._send_packet(req_id, TYPE_EXT_HEARTBEAT_ACK, "")
                elif pkt_type == TYPE_EXT_STREAM_DATA:
                    data = json.loads(payload)
                    with self.state_lock:
                        if req_id == 0:
                            old_cd = self.latest_snapshot.get("chunks_detail")
                            if old_cd and "chunks_detail" not in data:
                                data["chunks_detail"] = old_cd
                            self.latest_snapshot = data
                        elif req_id == 1:
                            self.latest_snapshot["chunks_detail"] = data.get("chunks_detail", [])
                        elif req_id >= 2:
                            cur_cd = self.latest_snapshot.setdefault("chunks_detail", [])
                            cur_cd.extend(data.get("chunks_detail", []))
                elif pkt_type == TYPE_RESPONSE:
                    with self.state_lock:
                        if req_id == 88888:
                            clean_txt = re.sub(r"§.", "", payload)
                            self.last_query_raw = clean_txt
                            self.query_rids_set = {int(m) for m in re.findall(r"#(\d+)", clean_txt)}
                        else:
                            self.last_rcon_reply = payload
        except Exception as e:
            with self.state_lock:
                self.last_error = str(e)
                self.connected = False
                self.running = False

    def set_stream_mode(self, mode: str, target_rid: int = -1, zoom: int = 2, query_cond: str = "") -> None:
        self.detail_mode = mode
        self.req_counter += 1
        q_part = f":{query_cond}" if query_cond else ""
        suffix = f":{target_rid}:{zoom}{q_part}" if (target_rid >= 0 or query_cond) else ""
        self._send_packet(self.req_counter, TYPE_EXT_STREAM_SUB, f"START:{mode}{suffix}")

    def run_silent_query(self, cond: str) -> None:
        raw_c = cond.strip()
        if not (raw_c.startswith('"') and raw_c.endswith('"')):
            raw_c = f'"{raw_c}"'
        self._send_packet(88888, TYPE_EXEC_COMMAND, f'regiontps query {raw_c}')

    def exec_command(self, cmd: str) -> None:
        self.req_counter += 1
        with self.state_lock:
            self.last_rcon_cmd = cmd
            self.last_rcon_reply = "(waiting...)"
        self._send_packet(self.req_counter, TYPE_EXEC_COMMAND, cmd.lstrip("/"))

    def close(self) -> None:
        self.running = False
        if self.sock:
            try:
                self._send_packet(999, TYPE_EXT_STREAM_SUB, "STOP")
            except Exception:
                pass
            try:
                self.sock.close()
            except Exception:
                pass

class FoliaHtopTUI:
    # (列名, JSON字段/虚拟键, 默认宽度, 对齐方式, 默认是否降序)
    COLUMNS = [
        ("RID",    "rid",      6, ">", False),
        ("WRK",    "wrk",      5, ">", False),
        ("TPS15s", "tps_15s",  7, ">", False),
        ("TPS1m",  "tps_1m",   7, ">", False),
        ("TPS5m",  "tps_5m",   7, ">", False),
        ("MSPT",   "mspt_15s", 7, ">", True),
        ("ENT",    "ent",      7, ">", True),
        ("PLR",    "plr",      5, ">", True),
        ("CHK",    "chk",      7, ">", True),
        ("COMM",   "comm",     0, "<", False),
    ]

    def __init__(self, client: ExtendedRconClient):
        self.CHUNK_COLUMNS = [
            ("CHUNK(X,Z)", "chunk", 14, "<", False),
            ("BLOCK(X,Y,Z)", "block", 17, "<", False),
            ("TAG", "t", 4, "<", False),
            ("ENT", "ent", 5, ">", True),
            ("TILE", "tile", 5, ">", True),
            ("TOP", "score", 0, "<", True),
        ]
        self.chunk_sort_idx = 5
        self.chunk_sort_rev = True
        self.chunk_hdr_zones = []
        self.client = client
        self.view_mode = "REGION"; self.client.latest_snapshot.pop("chunks_detail", None)
        self.selected_idx = 0
        self.scroll_offset = 0
        self.detail_scroll = 0
        self.h_scroll = 0
        self.detail_tab = "ENTITY"
        self.map_cursor = None
        self.follow_player = None
        self._map_view_info = None
        self.map_zoom = 2
        self.selected_rid: Optional[int] = None
        self.sort_idx = 5  # 默认按 MSPT 降序
        self.sort_reverse = True
        self.search_term = ""
        self.filter_term = ""
        self.query_term = ""
        self.query_last_ts = 0.0
        self.show_help = False
        self.header_zones = []
        self.footer_zones = []
        self.last_click_time = 0.0
        self.last_click_row = -1

    def _draw_bar(self, win, y: int, x: int, label: str, pct: float, suffix: str, max_w: int) -> None:
        avail = max_w - x
        if avail < len(label) + len(suffix) + 1:
            return
        clamped = max(0.0, min(100.0, pct))
        color = curses.color_pair(2) if clamped < 50 else (curses.color_pair(3) if clamped < 80 else curses.color_pair(4))
        bar_w = min(20, avail - len(label) - len(suffix) - 2)
        if bar_w < 2:
            # 极窄屏幕下自动退化为紧凑数值标签，不丢数据
            win.addstr(y, x, f"{label}:", curses.color_pair(6))
            win.addstr(y, x + len(label) + 1, suffix[: avail - len(label) - 1], color | curses.A_BOLD)
            return
        filled = int(round(bar_w * clamped / 100.0))
        win.addstr(y, x, f"{label}[", curses.color_pair(6) | curses.A_BOLD)
        win.addstr(y, x + len(label) + 1, "|" * filled, color | curses.A_BOLD)
        win.addstr(y, x + len(label) + 1 + filled, " " * (bar_w - filled))
        win.addstr(y, x + len(label) + 1 + bar_w, f"{suffix}]", curses.color_pair(6) | curses.A_BOLD)

    def _prompt_input(self, stdscr, title: str, initial: str = "") -> Optional[str]:
        curses.curs_set(1)
        buf = list(initial)
        pos = len(buf)
        scroll = 0
        while True:
            h, w = stdscr.getmaxyx()
            prefix = f" {title}: "
            avail = max(4, w - len(prefix) - 2)
            if pos < scroll:
                scroll = pos
            elif pos > scroll + avail:
                scroll = pos - avail
            vis_slice = "".join(buf[scroll : scroll + avail])
            l_ind = "<" if scroll > 0 else ""
            r_ind = ">" if scroll + avail < len(buf) else ""
            bar = f"{prefix}{l_ind}{vis_slice}{r_ind}"
            stdscr.move(h - 2, 0)
            stdscr.clrtoeol()
            stdscr.addstr(h - 2, 0, bar.ljust(w - 1)[: w - 1], curses.color_pair(5))
            cur_x = min(w - 2, len(prefix) + len(l_ind) + (pos - scroll))
            stdscr.move(h - 2, max(0, cur_x))
            stdscr.refresh()

            ch = stdscr.getch()
            if ch in (10, 13):
                curses.curs_set(0)
                return "".join(buf)
            elif ch == 27:
                n1 = stdscr.getch()
                if n1 in (79, 91):
                    n2 = stdscr.getch()
                    if n2 == 67:
                        pos = min(len(buf), pos + 1)
                    elif n2 == 68:
                        pos = max(0, pos - 1)
                    elif n2 == 72:
                        pos = 0
                    elif n2 == 70:
                        pos = len(buf)
                    elif n2 == 51:
                        stdscr.getch()
                        if pos < len(buf):
                            buf.pop(pos)
                else:
                    curses.curs_set(0)
                    return None
            elif ch == curses.KEY_LEFT:
                pos = max(0, pos - 1)
            elif ch == curses.KEY_RIGHT:
                pos = min(len(buf), pos + 1)
            elif ch in (curses.KEY_HOME, 1):
                pos = 0
            elif ch in (curses.KEY_END, 5):
                pos = len(buf)
            elif ch == 21:
                buf.clear()
                pos = 0
                scroll = 0
            elif ch in (curses.KEY_BACKSPACE, 127, 8):
                if pos > 0:
                    buf.pop(pos - 1)
                    pos -= 1
            elif ch == curses.KEY_DC:
                if pos < len(buf):
                    buf.pop(pos)
            elif 32 <= ch <= 126:
                buf.insert(pos, chr(ch))
                pos += 1

    def _render_header(self, stdscr, g: Dict[str, Any], connected: bool, err: str, w: int) -> int:
        workers = g.get("workers", [])
        wrk_cnt = g.get("worker_count", len(workers))
        compact = w < 75

        left_w = max(14, int(w * 0.48)) if compact else max(36, w // 2)
        if workers:
            cols = 2 if (len(workers) > 2 and left_w >= (22 if compact else 40)) else 1
            rows_needed = (len(workers) + cols - 1) // cols
            col_w = max(9, (left_w - 1) // cols)
            for idx, wk in enumerate(workers):
                r_off = idx % rows_needed
                c_off = idx // rows_needed
                x = 1 + c_off * col_w
                w_id = str(wk.get("wrk", idx))
                lbl = f"W{w_id}" if compact else f"W{w_id:<2}"
                ld = float(wk.get("load", 0.0))
                suf = f"{ld:.0f}%" if compact else f"{ld:4.1f}%"
                self._draw_bar(stdscr, r_off, x, lbl, ld, suf, x + col_w)
            worker_rows = rows_needed
        else:
            load_pct = float(g.get("global_load", 0.0))
            self._draw_bar(stdscr, 0, 1, "Load", load_pct, f"{load_pct:4.1f}%", left_w)
            worker_rows = 1

        right_x = left_w + 1
        right_w = w - right_x - 1
        if right_w >= 12:
            g_load = float(g.get("global_load", 0.0))
            ram_used = int(g.get("ram_used_mb", 0))
            ram_max = max(1, int(g.get("ram_max_mb", 1)))
            ram_pct = ram_used * 100.0 / ram_max
            mem_suf = f"{ram_used // 1024}G/{ram_max // 1024}G" if compact else f"{ram_used}/{ram_max}M"
            self._draw_bar(stdscr, 0, right_x, "GLd" if compact else "GLoad", g_load, f"{g_load:4.1f}%", w - 1)
            self._draw_bar(stdscr, 1, right_x, "Mem", ram_pct, mem_suf, w - 1)

            tps = float(g.get("tps", 20.0))
            mspt = float(g.get("mspt", 0.0))
            tps_col = curses.color_pair(2) if tps >= 18 else (curses.color_pair(3) if tps >= 15 else curses.color_pair(4))
            if compact:
                stdscr.addstr(2, right_x, "TPS:", curses.color_pair(6))
                stdscr.addstr(f"{tps:.1f}", tps_col | curses.A_BOLD)
                stdscr.addstr(f" {mspt:.1f}ms"[: max(0, right_w - 9)])
                summary = f"R:{g.get('regions', 0)} E:{g.get('entities', 0)} P:{g.get('players', 0)} C:{g.get('chunks', 0)}"
                stdscr.addstr(3, right_x, summary[:right_w], curses.color_pair(6))
            else:
                stdscr.addstr(2, right_x, "Workers: ", curses.color_pair(6))
                stdscr.addstr(f"{wrk_cnt:<3}", curses.A_BOLD)
                stdscr.addstr(" TPS: ", curses.color_pair(6))
                stdscr.addstr(f"{tps:5.2f}", tps_col | curses.A_BOLD)
                if right_w >= 38:
                    stdscr.addstr(f"  MSPT: {mspt:5.2f}ms"[: right_w - 24])
                summary = (
                    f"Rgn:{g.get('regions', 0)}  Ent:{g.get('entities', 0)}  "
                    f"Plr:{g.get('players', 0)}  Chk:{g.get('chunks', 0)}"
                )
                stdscr.addstr(3, right_x, summary[:right_w], curses.color_pair(6))

        header_rows = max(worker_rows, 4)
        col_name, _, _, _, _ = self.COLUMNS[self.sort_idx]
        sort_dir = "D" if (compact and self.sort_reverse) else ("A" if compact else ("DESC" if self.sort_reverse else "ASC"))
        h_hint = f" X+{self.h_scroll}" if self.h_scroll > 0 else ""
        if compact:
            status_line = f" W:{wrk_cnt} M:{self.client.detail_mode[:4]} S:{col_name}({sort_dir}){h_hint}"
        else:
            status_line = f" Workers:{wrk_cnt} | Mode:{self.client.detail_mode} | Sort:{col_name}({sort_dir}){h_hint}"
        if self.filter_term:
            status_line += f" F:'{self.filter_term}'"
        if self.search_term:
            status_line += f" /:'{self.search_term}'"
        if self.query_term:
            q_err = getattr(self, "last_query_err", "")
            q_hits = len(getattr(self, "last_query_rids", set()))
            status_line += f" Q:'{self.query_term}'({'ERR:'+q_err[:28] if q_err else f'Hit:{q_hits}'})"
        if not connected:
            status_line = f" [DISCONNECTED: {err}]"
        stdscr.addstr(header_rows, 0, status_line[: w - 1], curses.color_pair(4 if not connected else 3))

        topo_y = header_rows + 1
        if self.topo_events:
            line = f" Topo({len(self.topo_events)}): {self.topo_events[-1]} [E:Log]"
            stdscr.addstr(topo_y, 0, line.ljust(w - 1)[: w - 1], curses.color_pair(8) | curses.A_BOLD)
        else:
            stdscr.addstr(topo_y, 0, " Topo(0): Monitoring region merge/split events... [E:Log]"[: w - 1], curses.A_DIM)
        return topo_y + 1

    def _track_topology(self, snap: Dict[str, Any]) -> None:
        if not hasattr(self, "chunk_owners"):
            self.chunk_owners = {}
            self.recent_merged = {}
            self.topo_events = []
            self.show_topo_log = False
            self.topo_log_scroll = 0
            self.show_rcon_out = False
            self.rcon_out_scroll = 0

        regions = snap.get("regions", [])
        if not regions:
            return
        now = time.time()
        ts_str = time.strftime("%H:%M:%S", time.localtime(now))

        expired = [k for k, exp in self.recent_merged.items() if exp < now]
        for k in expired:
            del self.recent_merged[k]

        cur_rid = self.selected_rid if self.view_mode == "DETAIL" else -1
        target_r = next((r for r in regions if r.get("rid") == cur_rid), None)
        raw_cd = snap.get("chunks_detail", [])

        if target_r and raw_cd:
            w_name = str(target_r.get("world", "unknown"))
            prev_sources = {}
            for item in raw_cd:
                if isinstance(item, list) and len(item) >= 2:
                    cx, cz = int(itemgetter(0)(item)), int(itemgetter(1)(item))
                elif isinstance(item, dict) and "cx" in item and "cz" in item:
                    cx, cz = int(item["cx"]), int(item["cz"])
                else:
                    continue
                key = (w_name, cx, cz)
                old_rid = self.chunk_owners.get(key)
                if old_rid is not None and old_rid != cur_rid:
                    prev_sources.setdefault(old_rid, []).append((cx, cz))
                self.chunk_owners[key] = cur_rid

            for src_rid, moved_list in prev_sources.items():
                for cx, cz in moved_list:
                    self.recent_merged[(cx, cz)] = now + 6.0
                sample_cx, sample_cz = itemgetter(0)(moved_list)
                msg = f"[{ts_str}] MERGE: RID #{src_rid} -> RID #{cur_rid} (+{len(moved_list)} chunks @ {w_name} {sample_cx},{sample_cz})"
                self.topo_events.append(msg)

        active_rids = {int(r["rid"]): r for r in regions if "rid" in r}
        prev_rids = getattr(self, "_prev_active_rids", None)
        if prev_rids is not None:
            gone = set(prev_rids.keys()) - set(active_rids.keys())
            born = set(active_rids.keys()) - set(prev_rids.keys())
            if gone and active_rids:
                for g_id in gone:
                    gr = prev_rids[g_id]
                    w_name = str(gr.get("world", ""))
                    survivors = [r for r in active_rids.values() if str(r.get("world", "")) == w_name]
                    if survivors:
                        host = max(survivors, key=lambda x: int(x.get("chk", 0)))
                        msg = f"[{ts_str}] REGION MERGE/RETIRE: RID #{g_id} (Chk:{gr.get('chk',0)}) -> absorbed near RID #{host.get('rid')} ({w_name})"
                        self.topo_events.append(msg)
            if born and prev_rids:
                for b_id in born:
                    br = active_rids[b_id]
                    w_name = str(br.get("world", ""))
                    peers = [r for r in prev_rids.values() if str(r.get("world", "")) == w_name and int(r.get("chk", 0)) > 10]
                    tag = "SPLIT/SPAWN" if peers else "SPAWN"
                    msg = f"[{ts_str}] REGION {tag}: RID #{b_id} created (Chk:{br.get('chk',0)} @ {w_name})"
                    self.topo_events.append(msg)
        if len(self.topo_events) > 80:
            self.topo_events = self.topo_events[-80:]
        self._prev_active_rids = active_rids

    def _render_map(self, stdscr, target, chunks_detail, top_y, h, w):
        if not chunks_detail:
            stdscr.addstr(top_y + 4, 2, "Waiting for chunk telemetry...", curses.color_pair(3))
            return

        cmap = {}
        for c in chunks_detail:
            cmap[(int(c["cx"]), int(c["cz"]))] = c

        p_chunks = set()
        for pc in target.get("player_chunks", []):
            if isinstance(pc, (list, tuple)) and len(pc) >= 2:
                p_chunks.add((int(itemgetter(0)(pc)), int(itemgetter(1)(pc))))

        all_cx = [cx for cx, _ in cmap.keys()]
        all_cz = [cz for _, cz in cmap.keys()]
        min_cx, max_cx = min(all_cx), max(all_cx)
        min_cz, max_cz = min(all_cz), max(all_cz)

        p_names = list(target.get("players", []))
        p_raw = list(target.get("player_chunks", []))
        if self.follow_player:
            if self.follow_player in p_names:
                p_idx = p_names.index(self.follow_player)
                if p_idx < len(p_raw) and isinstance(p_raw[p_idx], (list, tuple)) and len(p_raw[p_idx]) >= 2:
                    self.map_cursor = (int(itemgetter(0)(p_raw[p_idx])), int(itemgetter(1)(p_raw[p_idx])))
            else:
                self.follow_player = None

        if self.map_cursor is None:
            hot = itemgetter(0)(chunks_detail)
            self.map_cursor = (int(hot["cx"]), int(hot["cz"]))

        cur_cx, cur_cz = self.map_cursor
        map_top = top_y + 4
        map_h = max(3, h - map_top - 4)

        # 全终端兼容的 1~7 号高对比度前景色映射
        # 2=绿(草/林), 3=黄(沙/建筑/仓库), 4=红(热点/红石/刷怪/岩浆), 6=青(冰雪/末地), 7=蓝(海洋/河流), 0=白(山地)
        style_map = {
            "W": ("≈ ", 7, curses.A_BOLD),
            "L": ("≈ ", 4, curses.A_BOLD),
            "N": ("▒ ", 4, curses.A_DIM),
            "G": ("░ ", 2, curses.A_NORMAL),
            "S": ("▒ ", 3, curses.A_NORMAL),
            "B": ("⌂ ", 3, curses.A_BOLD),
            "H": ("❖ ", 3, curses.A_BOLD),
            "R": ("⚡", 4, curses.A_BOLD),
            "F": ("ᴥ ", 4, curses.A_BOLD),
            "P": ("⁂ ", 4, curses.A_BOLD),
            "I": ("❄ ", 6, curses.A_BOLD),
            "M": ("▲ ", 0, curses.A_BOLD),
            "L": ("♨ ", 4, curses.A_BOLD),
            "E": ("✦ ", 6, curses.A_BOLD),
        }

        if self.map_zoom == 1:
            # Zoom 1: 盲文点阵鸟瞰全图 (1 字符 = 2x4 区块)
            bits = {(0,0):0x01,(0,1):0x02,(0,2):0x04,(0,3):0x40,(1,0):0x08,(1,1):0x10,(1,2):0x20,(1,3):0x80}
            cx_cells, cz_cells = max(5, w - 4), map_h
            scx = min_cx if (max_cx - min_cx + 1) <= cx_cells * 2 else max(min_cx, min(max_cx - cx_cells * 2 + 1, cur_cx - cx_cells))
            scz = min_cz if (max_cz - min_cz + 1) <= cz_cells * 4 else max(min_cz, min(max_cz - cz_cells * 4 + 1, cur_cz - cz_cells * 2))
            for rz in range(cz_cells):
                sy = map_top + rz
                if sy >= h - 4:
                    break
                for rx in range(cx_cells):
                    sx = 2 + rx
                    if sx >= w - 1:
                        break
                    mask, dom_col, has_p, has_h, has_c, any_chunk = 0, 2, False, False, False, False
                    for dy in range(4):
                        for dx in range(2):
                            cx, cz = scx + rx * 2 + dx, scz + rz * 4 + dy
                            if (cx, cz) == (cur_cx, cur_cz):
                                has_c = True
                            if (cx, cz) in p_chunks:
                                has_p = True
                            ck = cmap.get((cx, cz))
                            if ck:
                                any_chunk = True
                                tc = ck.get("t", "G")
                                if tc not in ("W", "L") or ck.get("score", 0) > 0:
                                    mask |= bits[(dx, dy)]
                                if tc in ("R", "F", "P") or ck.get("score", 0) >= 80:
                                    has_h = True
                                elif not has_h:
                                    _, dom_col, _ = style_map.get(tc, ("░ ", 2, 0))
                    if has_c:
                        stdscr.addstr(sy, sx, "╋", curses.color_pair(1) | curses.A_BOLD)
                    elif has_p:
                        stdscr.addstr(sy, sx, "◈", curses.color_pair(1) | curses.A_BOLD)
                    elif has_h:
                        stdscr.addstr(sy, sx, "⁂", curses.color_pair(4) | curses.A_BOLD)
                    elif any_chunk and mask == 0:
                        stdscr.addstr(sy, sx, "≈", curses.color_pair(7))
                    elif mask > 0:
                        stdscr.addstr(sy, sx, chr(0x2800 + mask), curses.color_pair(dom_col))
                    else:
                        stdscr.addstr(sy, sx, "·", curses.A_DIM)

        elif self.map_zoom == 3:
            # Zoom 3: 5x2 大格数值透视模式
            cw, ch = 5, 2
            cols, rows = max(3, (w - 4) // cw), max(2, map_h // ch)
            scx = min_cx if (max_cx - min_cx + 1) <= cols else max(min_cx, min(max_cx - cols + 1, cur_cx - cols // 2))
            scz = min_cz if (max_cz - min_cz + 1) <= rows else max(min_cz, min(max_cz - rows + 1, cur_cz - rows // 2))
            for rz in range(rows):
                cz = scz + rz
                for rx in range(cols):
                    cx = scx + rx
                    sx, sy = 2 + rx * cw, map_top + rz * ch
                    if sy + 1 >= h - 4 or sx + cw >= w:
                        break
                    ck = cmap.get((cx, cz))
                    if not ck:
                        is_cur = (cx, cz) == (cur_cx, cur_cz)
                        attr = (curses.color_pair(1) | curses.A_BOLD) if is_cur else curses.A_DIM
                        stdscr.addstr(sy, sx, "[ · ]" if is_cur else "  ·  ", attr)
                        stdscr.addstr(sy + 1, sx, "UNLD " if is_cur else "     ", attr)
                        continue
                    tc = ck.get("t", "G")
                    gl, col_id, extra = style_map.get(tc, ("░ ", 2, 0))
                    if (cx, cz) in p_chunks:
                        g2 = "◈PLR"
                        attr = curses.color_pair(1) | curses.A_BOLD
                    else:
                        g2 = f"{gl.strip()}{ck.get('ent', 0)}"
                        attr = curses.color_pair(col_id) | extra
                    if (cx, cz) == (cur_cx, cur_cz):
                        attr = curses.color_pair(1) | curses.A_BOLD
                    sub = f"T:{ck.get('tile', 0)}"
                    stdscr.addstr(sy, sx, f"{g2:<5}"[:cw], attr)
                    stdscr.addstr(sy + 1, sx, f"{sub:<5}"[:cw], attr)

        else:
            # Zoom 2: 标准 2x1 战术图腾网格
            cols = max(5, (w - 4) // 2)
            span_x = max_cx - min_cx + 1
            span_z = max_cz - min_cz + 1
            scx = cur_cx - cols // 2
            scz = cur_cz - map_h // 2
            for ri in range(map_h):
                cz = scz + ri
                for ci in range(cols):
                    cx = scx + ci
                    sx, sy = 2 + ci * 2, map_top + ri
                    if sy >= h - 4 or sx + 1 >= w - 1:
                        break
                    ck = cmap.get((cx, cz))
                    if not ck:
                        is_cur = (cx, cz) == (cur_cx, cur_cz)
                        attr = (curses.color_pair(1) | curses.A_BOLD) if is_cur else curses.A_DIM
                        stdscr.addstr(sy, sx, "[]" if is_cur else "· ", attr)
                        continue
                    tc = ck.get("t", "G")
                    gl, col_id, extra = style_map.get(tc, ("░ ", 2, 0))
                    if tc == "G" and ck.get("y", 64) > 85:
                        extra = curses.A_BOLD
                    if (cx, cz) in p_chunks:
                        gl, col_id, extra = "◈ ", 1, curses.A_BOLD
                    if (cx, cz) == (cur_cx, cur_cz):
                        stdscr.addstr(sy, sx, "[]", curses.color_pair(1) | curses.A_BOLD)
                    elif (cx, cz) in getattr(self, "recent_merged", {}):
                        stdscr.addstr(sy, sx, gl, curses.color_pair(8) | curses.A_BOLD)
                    else:
                        stdscr.addstr(sy, sx, gl, curses.color_pair(col_id) | extra)

        self._map_view_info = (map_top, self.map_zoom, scx, scz, map_h, w)
        sel = cmap.get((cur_cx, cur_cz), {})
        if h - 4 > map_top:
            stdscr.addstr(h - 4, 1, f"[Zoom {self.map_zoom}/3 (+/-) | P:Follow({self.follow_player or 'OFF'})] ◈Plr ⁂Item ⚡Redstone ❖Storage ᴥFarm ⌂Base ≈Water ▲Mount"[: w - 2], curses.color_pair(6))
        if h - 3 > map_top:
            bx = (cur_cx << 4) + 8
            bz = (cur_cz << 4) + 8
            x0, x1 = cur_cx << 4, (cur_cx << 4) + 15
            z0, z1 = cur_cz << 4, (cur_cz << 4) + 15
            reg_x, reg_z = cur_cx >> 5, cur_cz >> 5
            if sel:
                pin = f" Pin:{sel['pin']}" if "pin" in sel else ""
                probe = (
                    f"Chunk({cur_cx},{cur_cz}) [r.{reg_x}.{reg_z}] | "
                    f"Center({bx},{sel.get('y', 64)},{bz}) Box[{x0}..{x1},{z0}..{z1}]{pin} | "
                    f"E:{sel.get('ent', 0)} T:{sel.get('tile', 0)} {sel.get('top') or '-'} (T:PrintTP)"
                )
            else:
                probe = (
                    f"Chunk({cur_cx},{cur_cz}) [r.{reg_x}.{reg_z}] | "
                    f"Center({bx},64,{bz}) Box[{x0}..{x1},{z0}..{z1}] | Unloaded/Outside Region"
                )
            stdscr.addstr(h - 3, 1, probe[: w - 2], curses.color_pair(3) | curses.A_BOLD)

    def _sort_chunks(self, chunks_detail: List[Dict[str, Any]]) -> None:
        s_idx = int(getattr(self, "chunk_sort_idx", 5)) % len(self.CHUNK_COLUMNS)
        s_rev = bool(getattr(self, "chunk_sort_rev", True))
        _, skey, _, _, _ = self.CHUNK_COLUMNS[s_idx]

        def _ck_key(c: Dict[str, Any]):
            cx, cz = int(c.get("cx", 0)), int(c.get("cz", 0))
            if skey == "chunk":
                return (cx, cz)
            if skey == "block":
                return (int(c.get("bx", 0)), int(c.get("y", 64)), int(c.get("bz", 0)), cx, cz)
            if skey == "t":
                return (str(c.get("t", "")), cx, cz)
            if skey == "ent":
                return (int(c.get("ent", 0)), int(c.get("tile", 0)), cx, cz)
            if skey == "tile":
                return (int(c.get("tile", 0)), int(c.get("ent", 0)), cx, cz)
            if not s_rev:
                top_name = str(c.get("top") or "")
                return (1 if not top_name else 0, top_name, int(c.get("score", 0)), cx, cz)
            return (int(c.get("score", 0)), int(c.get("ent", 0)), int(c.get("tile", 0)), cx, cz)

        chunks_detail.sort(key=_ck_key, reverse=s_rev)

    def _render_detail(self, stdscr, snap, regions, top_y, h, w):
        hs = getattr(self, 'h_scroll', 0)
        target = next((r for r in regions if r.get("rid") == self.selected_rid), None)
        raw_cd = snap.get("chunks_detail", [])
        chunks_detail = []
        get_8 = itemgetter(0, 1, 2, 3, 4, 5, 6, 7)
        for idx_iter, item in enumerate(raw_cd):
            if isinstance(item, list) and len(item) >= 8:
                cx, cz, y, tc, ent, tile, score, top = get_8(item)
                cx, cz, y, ent, tile, score = int(cx), int(cz), int(y), int(ent), int(tile), int(score)
                d = {
                    "cx": cx, "cz": cz,
                    "bx": (cx << 4) + 8, "bz": (cz << 4) + 8,
                    "y": y, "t": tc,
                    "ent": ent, "tile": tile, "score": score,
                    "top": top,
                }
                if len(item) > 8 and item.count("") == 0:
                    d["pin"] = tuple(item).__getitem__(8)
                chunks_detail.append(d)
            elif isinstance(item, dict):
                chunks_detail.append(item)

        ent_items = list((target.get("entity_counts", {}) if target else {}).items())
        plr_list = list(target.get("players", [])) if target else []

        # PLAYERS 视图按终端宽度自动计算列数 (每列宽 20 字符)
        plr_cols = max(1, (w - 4) // 20)
        plr_rows_total = (len(plr_list) + plr_cols - 1) // plr_cols if plr_list else 0

        if self.detail_tab == "CHUNK":
            total_items = len(chunks_detail)
        elif self.detail_tab == "PLAYERS":
            total_items = plr_rows_total
        else:
            total_items = len(ent_items)

        avail_rows = max(1, (h - 2) - (top_y + 5))
        self.detail_scroll = max(0, min(self.detail_scroll, max(0, total_items - avail_rows)))

        header = f" REGION #{self.selected_rid} [{self.detail_tab}] (Tab/M:ENTITY/PLAYERS/MAP/CHUNK +/-:Zoom ESC:Back) "
        stdscr.addstr(top_y, 0, header.ljust(w - 1)[hs : hs + w - 1], curses.color_pair(1))
        if not target:
            stdscr.addstr(top_y + 2, 2, "Region retired or no longer active.", curses.color_pair(3))
            return

        c_arr = target.get("center") or [0, 0, 0]
        cx, cy, cz = itemgetter(0, 1, 2)(c_arr) if len(c_arr) >= 3 else (0, 0, 0)
        stdscr.addstr(top_y + 1, 1, f"World:{target.get('world')} Center:{cx},{cy},{cz} MSPT:{target.get('mspt_15s')} TPS:{target.get('tps_15s')} Chk:{target.get('chk')} Ent:{target.get('ent')}"[hs : hs + w - 2], curses.color_pair(6))

        plr_cnt = target.get("plr", len(plr_list))
        if not plr_list:
            plr_summary = f"Players ({plr_cnt}): -"
        else:
            joined = ", ".join(plr_list)
            max_p_len = max(10, w - 22)
            if len(joined) > max_p_len:
                plr_summary = f"Players ({plr_cnt}): {joined[:max_p_len - 18]}... (Tab->PLAYERS)"
            else:
                plr_summary = f"Players ({plr_cnt}): {joined}"
        stdscr.addstr(top_y + 2, 1, plr_summary[hs : hs + w - 2])

        if self.detail_tab == "MAP":
            self._render_map(stdscr, target, chunks_detail, top_y, h, w)
        elif self.detail_tab == "PLAYERS":
            stdscr.addstr(top_y + 4, 1, f"Online Players Grid ({len(plr_list)} named / {plr_cnt} total) - Up/Down to Scroll:", curses.color_pair(5))
            for r_off in range(avail_rows):
                row_idx = self.detail_scroll + r_off
                if row_idx >= plr_rows_total or top_y + 5 + r_off >= h - 2:
                    break
                row_parts = []
                for c_off in range(plr_cols):
                    p_idx = row_idx * plr_cols + c_off
                    if p_idx < len(plr_list):
                        pname = plr_list[p_idx]
                        row_parts.append(f"{p_idx + 1:>3}. {pname:<14}"[:19])
                stdscr.addstr(top_y + 5 + r_off, 2, " ".join(row_parts)[: w - 3], curses.color_pair(2))
        elif self.detail_tab == "CHUNK":
            self._sort_chunks(chunks_detail)
            c_avail = max(1, avail_rows - 1)
            if chunks_detail:
                if getattr(self, "chunk_moved", False):
                    self.chunk_idx = max(0, min(self.chunk_idx, len(chunks_detail) - 1))
                    self.chunk_moved = False
                elif getattr(self, "selected_chunk_coord", None) is not None:
                    found_i = next((i for i, c in enumerate(chunks_detail) if (int(c["cx"]), int(c["cz"])) == self.selected_chunk_coord), None)
                    if found_i is not None:
                        self.chunk_idx = found_i
                    else:
                        self.chunk_idx = max(0, min(self.chunk_idx, len(chunks_detail) - 1))
                else:
                    self.chunk_idx = max(0, min(self.chunk_idx, len(chunks_detail) - 1))
                cur_item = chunks_detail[self.chunk_idx]
                self.selected_chunk_coord = (int(cur_item["cx"]), int(cur_item["cz"]))
            else:
                self.chunk_idx = 0
            if self.chunk_idx < self.detail_scroll:
                self.detail_scroll = self.chunk_idx
            elif self.chunk_idx >= self.detail_scroll + c_avail:
                self.detail_scroll = self.chunk_idx - c_avail + 1

            self.chunk_hdr_zones = []
            ch_parts = []
            cur_x = 1
            for idx, (cname, _, cw, align, _) in enumerate(self.CHUNK_COLUMNS):
                arrow = ("▼" if self.chunk_sort_rev else "▲") if idx == self.chunk_sort_idx else ""
                lbl = f"{cname}{arrow}" if cw > 0 else f"{cname}{arrow} (Enter:Map, T:PrintTP)"
                if cw > 0:
                    cell = f"{lbl:>{cw}}" if align == ">" else f"{lbl:<{cw}}"
                    part = cell + " "
                else:
                    part = lbl
                sx = cur_x
                ex = (cur_x + len(part) - 1) if cw > 0 else (w - 2)
                self.chunk_hdr_zones.append((sx - hs, ex - hs, idx))
                ch_parts.append(part)
                cur_x += len(part)
            stdscr.addstr(top_y + 4, 1, "".join(ch_parts).ljust(hs + w - 2)[hs : hs + w - 2], curses.color_pair(5))

            for idx in range(c_avail):
                real_i = self.detail_scroll + idx
                if real_i >= len(chunks_detail) or top_y + 5 + idx >= h - 3:
                    break
                ck = chunks_detail[real_i]
                c_str = f"{ck.get('cx')},{ck.get('cz')}"
                b_str = f"{ck.get('bx')},{ck.get('y')},{ck.get('bz')}"
                line = f"{c_str:<14} {b_str:<17} {ck.get('t','-'):<4} {ck.get('ent',0):>5} {ck.get('tile',0):>5} {ck.get('top','-')}"
                attr = curses.color_pair(1) if real_i == self.chunk_idx else curses.color_pair(2)
                stdscr.addstr(top_y + 5 + idx, 1, line.ljust(hs + w - 2)[hs : hs + w - 2], attr)

            if chunks_detail and h - 3 > top_y + 4:
                sel_ck = chunks_detail[self.chunk_idx]
                scx, scz = int(sel_ck["cx"]), int(sel_ck["cz"])
                sbx, sbz = (scx << 4) + 8, (scz << 4) + 8
                probe = (
                    f"Selected [{self.chunk_idx + 1}/{len(chunks_detail)}] Chunk({scx},{scz}) [r.{scx >> 5}.{scz >> 5}] | "
                    f"Center({sbx},{sel_ck.get('y', 64)},{sbz}) Box[{scx << 4}..{(scx << 4) + 15},{scz << 4}..{(scz << 4) + 15}]"
                )
                stdscr.addstr(h - 3, 1, probe[hs : hs + w - 2], curses.color_pair(3) | curses.A_BOLD)

        else:
            stdscr.addstr(top_y + 4, 1, "Entity Breakdown (Tab/M: PLAYERS / MAP / CHUNK):", curses.A_BOLD)
            for idx, (eid, cnt) in enumerate(ent_items[self.detail_scroll : self.detail_scroll + avail_rows]):
                if top_y + 5 + idx >= h - 2:
                    break
                stdscr.addstr(top_y + 5 + idx, 3, f"{eid:<35} : {cnt}"[: w - 4], curses.color_pair(2))

    def _sort_regions(self, regions: List[Dict[str, Any]]) -> None:
        _, sort_key, _, _, _ = self.COLUMNS[self.sort_idx]

        def _extract(r: Dict[str, Any]):
            if sort_key == "wrk":
                v = str(r.get("wrk", "-"))
                return (0, int(v)) if v.isdigit() else (1, v)
            if sort_key == "comm":
                c = r.get("center") or [0, 0, 0]
                return (str(r.get("world", "")), c[0], c[2])
            val = r.get(sort_key, 0)
            if isinstance(val, (int, float)):
                return val
            s = str(val)
            try:
                return float(s)
            except ValueError:
                return s

        regions.sort(key=_extract, reverse=bool(self.sort_reverse))

    def _render_table(self, stdscr, regions: List[Dict[str, Any]], top_y: int, h: int, w: int) -> None:
        self.header_zones = []
        hdr_parts = []
        cur_x = 0
        for idx, (col_name, _, col_w, align, _) in enumerate(self.COLUMNS):
            arrow = ("▼" if self.sort_reverse else "▲") if idx == self.sort_idx else ""
            label = f"{col_name}{arrow}"
            if col_w > 0:
                cell = f"{label:>{col_w}}" if align == ">" else f"{label:<{col_w}}"
                part = cell + " "
            else:
                part = " " + label
            start_x = cur_x - self.h_scroll
            end_x = (cur_x + len(part) - 1 - self.h_scroll) if col_w > 0 else w - 1
            if end_x >= 0 and start_x < w:
                self.header_zones.append((max(0, start_x), min(w - 1, end_x), idx))
            hdr_parts.append(part)
            cur_x += len(part)

        col_hdr = "".join(hdr_parts)
        vis_hdr = col_hdr[self.h_scroll:].ljust(w - 1)[: w - 1]
        stdscr.addstr(top_y, 0, vis_hdr, curses.color_pair(5))

        visible_rows = max(1, h - top_y - 3)
        if self.selected_idx < self.scroll_offset:
            self.scroll_offset = self.selected_idx
        elif self.selected_idx >= self.scroll_offset + visible_rows:
            self.scroll_offset = self.selected_idx - visible_rows + 1

        for i in range(visible_rows):
            r_idx = self.scroll_offset + i
            if r_idx >= len(regions):
                break
            r = regions[r_idx]
            c = r.get("center") or [0, 0, 0]
            comm = f"{r.get('world')} @ {c[0]},{c[1]},{c[2]}"
            plrs = r.get("players") or []
            if plrs:
                if len(plrs) <= 3:
                    comm += f" [{','.join(plrs)}]"
                else:
                    comm += f" [{','.join(plrs[:3])} +{len(plrs) - 3} more]"
            rid_val = int(r.get("rid", -1))
            is_q = bool(self.query_term and rid_val in getattr(self, "last_query_rids", set()))
            raw_line = f"{rid_val} {r.get('wrk', '-')} {comm}"
            is_match = bool(self.search_term and self.search_term.lower() in raw_line.lower())
            prefix_sym = "*" if is_q else ("+" if is_match else "")
            rid_tag = f"{prefix_sym}{rid_val}"
            line = (
                f"{rid_tag:>6} {str(r.get('wrk', '-')):>5} {r.get('tps_15s', 20.0):>7.2f} "
                f"{r.get('tps_1m', 20.0):>7.2f} {r.get('tps_5m', 20.0):>7.2f} "
                f"{r.get('mspt_15s', 0.0):>7.2f} {r.get('ent', 0):>7} "
                f"{r.get('plr', 0):>5} {r.get('chk', 0):>7}  {comm}"
            )
            is_sel = r_idx == self.selected_idx
            if (is_q or is_match) and is_sel:
                attr = curses.color_pair(10) | curses.A_BOLD
            elif is_q or is_match:
                attr = curses.color_pair(11) | curses.A_BOLD
            elif is_sel:
                attr = curses.color_pair(1)
            else:
                attr = curses.A_NORMAL
            vis_line = line[self.h_scroll:].ljust(w - 1)[: w - 1]
            stdscr.addstr(top_y + 1 + i, 0, vis_line, attr)

    def run(self, stdscr) -> None:
        curses.curs_set(0)
        if hasattr(curses, 'set_escdelay'): curses.set_escdelay(25)
        stdscr.nodelay(True)
        stdscr.keypad(True)
        curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION)
        curses.mouseinterval(0)
        curses.start_color()
        curses.use_default_colors()

        if curses.COLORS >= 256:
            curses.init_pair(1, 16, 45)
            curses.init_pair(2, 46, -1)
            curses.init_pair(3, 226, -1)
            curses.init_pair(4, 196, -1)
            curses.init_pair(5, 16, 46)
            curses.init_pair(6, 51, -1)
            curses.init_pair(7, 39, -1)
            curses.init_pair(8, 231, 28)
            curses.init_pair(10, 16, 226)
            curses.init_pair(11, 226, -1)
        else:
            curses.init_pair(1, curses.COLOR_BLACK, curses.COLOR_CYAN)
            curses.init_pair(2, curses.COLOR_GREEN, -1)
            curses.init_pair(3, curses.COLOR_YELLOW, -1)
            curses.init_pair(4, curses.COLOR_RED, -1)
            curses.init_pair(5, curses.COLOR_BLACK, curses.COLOR_GREEN)
            curses.init_pair(6, curses.COLOR_CYAN, -1)
            curses.init_pair(7, curses.COLOR_BLUE, -1)
            curses.init_pair(10, curses.COLOR_BLACK, curses.COLOR_YELLOW)
            curses.init_pair(11, curses.COLOR_YELLOW, -1)

        while True:
            with self.client.state_lock:
                snap = self.client.latest_snapshot
                connected = self.client.connected
                err = self.client.last_error
                rcon_reply = self.client.last_rcon_reply

            stdscr.erase()
            h, w = stdscr.getmaxyx()
            if h < 8 or w < 32:
                stdscr.addstr(0, 0, "Too small (min 32x8)")
                stdscr.refresh()
                time.sleep(0.1)
                continue

            g = snap.get("global", {})
            regions: List[Dict[str, Any]] = list(snap.get("regions", []))
            self.last_query_rids = {int(x) for x in snap.get("query_rids", [])}
            self.last_query_err = str(snap.get("query_err", ""))
            self._track_topology(snap)
            pass
            top_y = self._render_header(stdscr, g, connected, err, w)

            if self.show_help:
                help_lines = [
                    "=== Folia-htop Keybindings & Mouse ===",
                    "Up/Down/Wheel: Scroll | Left/Right/0: Horizontal Scroll",
                    "Click Header: Sort (Click again to invert)",
                    "F1:Help F2:Mode F3:Search F4:Filter F6:Sort I:Invert",
                    "F7/DblClick:Detail F8/ESC:Back F9:RCON F10/q:Quit",
                ]
                for idx, line in enumerate(help_lines):
                    if top_y + 1 + idx < h - 2:
                        stdscr.addstr(top_y + 1 + idx, 2, line[: w - 3], curses.color_pair(2))
            elif self.view_mode == "DETAIL" and self.selected_rid is not None:
                self._render_detail(stdscr, snap, regions, top_y, h, w)
            else:
                if self.filter_term:
                    ft = self.filter_term.lower()
                    regions = [
                        r for r in regions
                        if ft in str(r.get("rid", "")).lower()
                        or ft in str(r.get("world", "")).lower()
                        or any(ft in p.lower() for p in r.get("players", []))
                    ]
                self._sort_regions(regions)
                self.selected_idx = max(0, min(self.selected_idx, len(regions) - 1)) if regions else 0
                self._render_table(stdscr, regions, top_y, h, w)

            if rcon_reply:
                stdscr.addstr(h - 2, 0, f" RCON> {rcon_reply.replace(chr(10), ' | ')}"[: w - 1], curses.color_pair(6))

            keys = [
                ("1/F1", "Help", curses.KEY_F1), ("2/F2", "Mode", curses.KEY_F2),
                ("3/F3", "Search", curses.KEY_F3), ("4/F4", "Filter", curses.KEY_F4), ("5/F5", "Query", curses.KEY_F5),
                ("6/F6", "Sort", curses.KEY_F6), ("7/F7", "Detail", curses.KEY_F7),
                ("8/F8", "Back", curses.KEY_F8), ("9/F9", "RCON", curses.KEY_F9),
                ("Q/F10", "Quit", curses.KEY_F10)
            ]
            self.footer_zones = []
            kx = 0
            for k_label, k_desc, k_code in keys:
                btn_w = len(k_label) + len(k_desc) + 1
                if kx + btn_w >= w:
                    break
                self.footer_zones.append((kx, kx + btn_w - 1, k_code))
                stdscr.addstr(h - 1, kx, k_label, curses.A_BOLD)
                kx += len(k_label)
                stdscr.addstr(h - 1, kx, k_desc + " ", curses.color_pair(5))
                kx += len(k_desc) + 1

            if getattr(self, "show_topo_log", False) or getattr(self, "show_rcon_out", False):
                import unicodedata, re as _re
                def _wrap_cells(text_str: str, max_cols: int) -> List[str]:
                    res_lines = []
                    for para in (text_str or "").splitlines() or [""]:
                        if not para:
                            res_lines.append("")
                            continue
                        cur_buf, cur_w = [], 0
                        for ch_i in para:
                            cw = 2 if unicodedata.east_asian_width(ch_i) in ("W", "F") else 1
                            if cur_w + cw > max_cols and cur_buf:
                                res_lines.append("".join(cur_buf))
                                cur_buf, cur_w = [ch_i], cw
                            else:
                                cur_buf.append(ch_i)
                                cur_w += cw
                        if cur_buf:
                            res_lines.append("".join(cur_buf))
                    return res_lines

                box_h = max(6, h - 4)
                box_w = max(16, w - 2)
                by, bx = 2, 1
                inner_w = max(8, box_w - 4)
                vis_rows = max(1, box_h - 2)
                for r in range(box_h):
                    if by + r < h - 1:
                        stdscr.addstr(by + r, bx, " " * box_w, curses.color_pair(1))

                if getattr(self, "show_topo_log", False):
                    evs_all = list(reversed(getattr(self, "topo_events", [])))
                    title = f" Topo Log ({len(evs_all)}) [Up/Dn | E/ESC:Close] "
                    stdscr.addstr(by, bx + 1, title[: box_w - 2], curses.color_pair(1) | curses.A_BOLD)
                    if not evs_all:
                        stdscr.addstr(by + 2, bx + 2, "No merge/split events yet..."[:inner_w], curses.color_pair(1))
                    else:
                        wrapped_ev = []
                        for ev_item in evs_all:
                            wrapped_ev.extend(_wrap_cells(ev_item, inner_w))
                        max_sc = max(0, len(wrapped_ev) - vis_rows)
                        self.topo_log_scroll = max(0, min(getattr(self, "topo_log_scroll", 0), max_sc))
                        for idx, ln in enumerate(wrapped_ev[self.topo_log_scroll : self.topo_log_scroll + vis_rows]):
                            if by + 1 + idx < h - 1:
                                stdscr.addstr(by + 1 + idx, bx + 2, ln, curses.color_pair(1))
                else:
                    rcmd = getattr(self.client, "last_rcon_cmd", "") or "None"
                    title = f" RCON: /{rcmd} [Up/Dn | O/ESC:Close] "
                    stdscr.addstr(by, bx + 1, title[: box_w - 2], curses.color_pair(1) | curses.A_BOLD)
                    raw_out = _re.sub(r"§.", "", getattr(self.client, "last_rcon_reply", "") or "")
                    wrapped_out = _wrap_cells(raw_out, inner_w)
                    if not raw_out.strip():
                        stdscr.addstr(by + 2, bx + 2, "No RCON output yet. Press 9 to run."[:inner_w], curses.color_pair(1))
                    else:
                        max_sc = max(0, len(wrapped_out) - vis_rows)
                        self.rcon_out_scroll = max(0, min(getattr(self, "rcon_out_scroll", 0), max_sc))
                        for idx, ln in enumerate(wrapped_out[self.rcon_out_scroll : self.rcon_out_scroll + vis_rows]):
                            if by + 1 + idx < h - 1:
                                stdscr.addstr(by + 1 + idx, bx + 2, ln, curses.color_pair(1))

            stdscr.refresh()

            ch = stdscr.getch()
            if ch == -1:
                time.sleep(0.05)
                continue
            if ch == curses.KEY_MOUSE:
                try:
                    _, mx, my, _, bstate = curses.getmouse()
                except curses.error:
                    continue
                if bstate & getattr(curses, "BUTTON4_PRESSED", 0):
                    if self.view_mode == "DETAIL" and self.detail_tab == "MAP":
                        if self.map_zoom < 3:
                            self.map_zoom += 1
                            self.client.set_stream_mode("EXTENSIVE", self.selected_rid, self.map_zoom)
                    elif self.view_mode == "DETAIL" and self.detail_tab == "CHUNK":
                        self.chunk_idx = max(0, self.chunk_idx - 1); self.chunk_moved = True
                    elif self.view_mode == "DETAIL":
                        self.detail_scroll = max(0, self.detail_scroll - 1)
                    else:
                        self.selected_idx = max(0, self.selected_idx - 1)
                    continue
                if bstate & getattr(curses, "BUTTON5_PRESSED", 0):
                    if self.view_mode == "DETAIL" and self.detail_tab == "MAP":
                        if self.map_zoom > 1:
                            self.map_zoom -= 1
                            self.client.set_stream_mode("EXTENSIVE", self.selected_rid, self.map_zoom)
                    elif self.view_mode == "DETAIL" and self.detail_tab == "CHUNK":
                        self.chunk_idx += 1; self.chunk_moved = True
                    elif self.view_mode == "DETAIL":
                        self.detail_scroll += 1
                    else:
                        self.selected_idx += 1
                    continue
                if bstate & (curses.BUTTON1_CLICKED | curses.BUTTON1_PRESSED):
                    if my == h - 1:
                        matched_code = next((code for x1, x2, code in self.footer_zones if x1 <= mx <= x2), None)
                        if matched_code is not None:
                            ch = matched_code
                        else:
                            continue
                    elif self.view_mode == "DETAIL" and not self.show_help:
                        if self.detail_tab == "CHUNK" and my == top_y + 4:
                            clicked_c_col = next((ci for x1, x2, ci in self.chunk_hdr_zones if x1 <= mx <= x2), None)
                            if clicked_c_col is not None:
                                if clicked_c_col == self.chunk_sort_idx:
                                    self.chunk_sort_rev = not self.chunk_sort_rev
                                else:
                                    self.chunk_sort_idx = clicked_c_col
                                    self.chunk_sort_rev = bool(itemgetter(4)(self.CHUNK_COLUMNS[clicked_c_col]))
                            continue
                        elif self.detail_tab == "CHUNK" and (top_y + 5) <= my < h - 3:
                            clicked_c = self.detail_scroll + (my - (top_y + 5))
                            now = time.monotonic()
                            if clicked_c == self.last_click_row and (now - self.last_click_time) < 0.4:
                                self.chunk_idx = clicked_c; self.chunk_moved = True
                                ch = 10
                            else:
                                self.chunk_idx = clicked_c; self.chunk_moved = True
                                self.last_click_time = now
                                self.last_click_row = clicked_c
                                continue
                        elif self.detail_tab == "MAP" and self._map_view_info:
                            self.follow_player = None
                            m_top, m_zoom, scx, scz, m_h, _ = self._map_view_info
                            if m_top <= my < m_top + m_h and mx >= 2:
                                ry, rx = my - m_top, mx - 2
                                if m_zoom == 1:
                                    self.map_cursor = (scx + rx * 2, scz + ry * 4)
                                elif m_zoom == 3:
                                    self.map_cursor = (scx + rx // 5, scz + ry // 2)
                                else:
                                    self.map_cursor = (scx + rx // 2, scz + ry)
                            continue
                        else:
                            continue
                    elif my == top_y and self.view_mode == "REGION" and not self.show_help:
                        clicked_col = next((c_idx for x1, x2, c_idx in self.header_zones if x1 <= mx <= x2), None)
                        if clicked_col is not None:
                            if clicked_col == self.sort_idx:
                                self.sort_reverse = not self.sort_reverse
                            else:
                                self.sort_idx = clicked_col
                                self.sort_reverse = bool(itemgetter(4)(self.COLUMNS[clicked_col]))
                        continue
                    elif (top_y + 1) <= my < h - 2 and self.view_mode == "REGION" and not self.show_help:
                        clicked_row = self.scroll_offset + (my - (top_y + 1))
                        if 0 <= clicked_row < len(regions):
                            now = time.monotonic()
                            if clicked_row == self.last_click_row and (now - self.last_click_time) < 0.4:
                                self.selected_idx = clicked_row
                                ch = curses.KEY_F7
                            else:
                                self.selected_idx = clicked_row
                                self.last_click_time = now
                                self.last_click_row = clicked_row
                                continue
                    else:
                        continue

            if ch == 27:
                n1 = stdscr.getch()
                if n1 in (79, 91):
                    n2 = stdscr.getch()
                    if n2 == 65:
                        ch = curses.KEY_UP
                    elif n2 == 66:
                        ch = curses.KEY_DOWN
                    elif n2 == 67:
                        ch = curses.KEY_RIGHT
                    elif n2 == 68:
                        ch = curses.KEY_LEFT
                elif ord("1") <= n1 <= ord("9"):
                    ch = getattr(curses, f"KEY_F{n1 - ord('0')}")
                elif n1 == ord("0"):
                    ch = curses.KEY_F10
                else:
                    if getattr(self, "show_rcon_out", False):
                        self.show_rcon_out = False
                        continue
                    if getattr(self, "show_topo_log", False):
                        self.show_topo_log = False
                        continue
                    if self.show_help:
                        self.show_help = False
                        continue
                    if self.view_mode == "DETAIL":
                        self.view_mode = "REGION"; self.client.latest_snapshot.pop("chunks_detail", None)
                        self.client.set_stream_mode("NONE", -1, self.map_zoom, self.query_term)
                        continue
                    if self.query_term or self.search_term or self.filter_term:
                        was_q = bool(self.query_term)
                        self.query_term = ""
                        self.search_term = ""
                        self.filter_term = ""
                        self.last_query_rids = set()
                        self.last_query_err = ""
                        if was_q:
                            self.client.set_stream_mode(self.client.detail_mode, -1, self.map_zoom, "")
                        continue
            if self.view_mode == "DETAIL" and self.detail_tab == "MAP" and not self.show_help:
                if ch in (curses.KEY_UP, ord("k"), ord("K"), ord("w"), ord("W")):
                    cx, cz = self.map_cursor or (0, 0)
                    self.map_cursor = (cx, cz - 1)
                    self.follow_player = None
                    continue
                elif ch in (curses.KEY_DOWN, ord("j"), ord("J"), ord("s"), ord("S")):
                    cx, cz = self.map_cursor or (0, 0)
                    self.map_cursor = (cx, cz + 1)
                    self.follow_player = None
                    continue
                elif ch in (curses.KEY_LEFT, ord("h"), ord("H"), ord("a"), ord("A")):
                    cx, cz = self.map_cursor or (0, 0)
                    self.map_cursor = (cx - 1, cz)
                    self.follow_player = None
                    continue
                elif ch in (curses.KEY_RIGHT, ord("l"), ord("L"), ord("d"), ord("D")):
                    cx, cz = self.map_cursor or (0, 0)
                    self.map_cursor = (cx + 1, cz)
                    self.follow_player = None
                    continue

            if ord("1") <= ch <= ord("9"):
                ch = getattr(curses, f"KEY_F{ch - ord('0')}")
            elif ch == ord(")"):
                ch = curses.KEY_F10

            if ch in (curses.KEY_F10, ord("q"), ord("Q")):
                break
            elif ch == curses.KEY_F1:
                self.show_help = not self.show_help
            elif ch == curses.KEY_F2:
                modes = ["NONE", "DETAIL", "EXTENSIVE"]
                self.client.set_stream_mode(modes[(modes.index(self.client.detail_mode) + 1) % len(modes)], -1, self.map_zoom, self.query_term)
            elif ch == curses.KEY_F3:
                res = self._prompt_input(stdscr, "Search", self.search_term)
                if res is not None:
                    self.search_term = res
            elif ch == curses.KEY_F5:
                res = self._prompt_input(stdscr, "Query", self.query_term)
                if res is not None:
                    self.query_term = res.strip()
                    self.client.set_stream_mode(self.client.detail_mode, self.selected_rid if self.view_mode == "DETAIL" else -1, self.map_zoom, self.query_term)
            elif ch == curses.KEY_F4:
                res = self._prompt_input(stdscr, "Filter", self.filter_term)
                if res is not None:
                    self.filter_term = res
                    self.selected_idx = 0
            elif getattr(self, "show_help", False) or getattr(self, "show_topo_log", False) or getattr(self, "show_rcon_out", False):
                if ch in (ord("o"), ord("O")) and getattr(self, "show_rcon_out", False):
                    self.show_rcon_out = False
                elif ch in (ord("e"), ord("E")) and getattr(self, "show_topo_log", False):
                    self.show_topo_log = False
                elif ch == curses.KEY_F1 and getattr(self, "show_help", False):
                    self.show_help = False
                elif getattr(self, "show_rcon_out", False):
                    if ch in (curses.KEY_UP, ord("k"), ord("K")):
                        self.rcon_out_scroll = max(0, getattr(self, "rcon_out_scroll", 0) - 1)
                    elif ch in (curses.KEY_DOWN, ord("j"), ord("J")):
                        self.rcon_out_scroll = getattr(self, "rcon_out_scroll", 0) + 1
                    elif ch == curses.KEY_PPAGE:
                        self.rcon_out_scroll = max(0, getattr(self, "rcon_out_scroll", 0) - 10)
                    elif ch == curses.KEY_NPAGE:
                        self.rcon_out_scroll = getattr(self, "rcon_out_scroll", 0) + 10
                elif getattr(self, "show_topo_log", False):
                    if ch in (curses.KEY_UP, ord("k"), ord("K")):
                        self.topo_log_scroll = max(0, getattr(self, "topo_log_scroll", 0) - 1)
                    elif ch in (curses.KEY_DOWN, ord("j"), ord("J")):
                        self.topo_log_scroll = getattr(self, "topo_log_scroll", 0) + 1
                    elif ch == curses.KEY_PPAGE:
                        self.topo_log_scroll = max(0, getattr(self, "topo_log_scroll", 0) - 10)
                    elif ch == curses.KEY_NPAGE:
                        self.topo_log_scroll = getattr(self, "topo_log_scroll", 0) + 10
                continue
            elif ch in (ord("o"), ord("O")) and not self.show_help:
                self.show_rcon_out = not getattr(self, "show_rcon_out", False)
                self.rcon_out_scroll = 0
            elif ch in (ord("e"), ord("E")) and not self.show_help:
                self.show_topo_log = not getattr(self, "show_topo_log", False)
            elif ch == curses.KEY_F6:
                if self.view_mode == "DETAIL" and self.detail_tab == "CHUNK":
                    self.chunk_sort_idx = (self.chunk_sort_idx + 1) % len(self.CHUNK_COLUMNS)
                    self.chunk_sort_rev = itemgetter(4)(self.CHUNK_COLUMNS[self.chunk_sort_idx])
                else:
                    self.sort_idx = (self.sort_idx + 1) % len(self.COLUMNS)
                    self.sort_reverse = itemgetter(4)(self.COLUMNS[self.sort_idx])
            elif ch in (ord("i"), ord("I")):
                if self.view_mode == "DETAIL" and self.detail_tab == "CHUNK":
                    self.chunk_sort_rev = not self.chunk_sort_rev
                else:
                    self.sort_reverse = not self.sort_reverse
            elif ch in (10, 13) and self.view_mode == "DETAIL" and not self.show_help:
                raw_cd = snap.get("chunks_detail", [])
                cd_list = []
                for idx_iter, item in enumerate(raw_cd):
                    if isinstance(item, list) and len(item) >= 3:
                        cx, cz, y, tc, ent, tile, score = itemgetter(0, 1, 2, 3, 4, 5, 6)(item); cx, cz, y, ent, tile, score = int(cx), int(cz), int(y), int(ent), int(tile), int(score)
                        cd_list.append({"cx": cx, "cz": cz, "bx": (cx << 4) + 8, "y": y, "bz": (cz << 4) + 8, "t": tc, "ent": ent, "tile": tile, "score": score})
                    elif isinstance(item, dict):
                        cd_list.append(item)
                self._sort_chunks(cd_list)
                if self.detail_tab == "CHUNK" and 0 <= self.chunk_idx < len(cd_list):
                    sel = cd_list[self.chunk_idx]
                    self.map_cursor = (int(sel["cx"]), int(sel["cz"]))
                    self.detail_tab = "MAP"
                elif self.detail_tab == "MAP" and self.map_cursor and cd_list:
                    match_i = next((i for i, c in enumerate(cd_list) if (int(c["cx"]), int(c["cz"])) == self.map_cursor), 0)
                    self.chunk_idx = match_i; self.selected_chunk_coord = self.map_cursor; self.chunk_moved = True
                    self.detail_scroll = max(0, match_i - 3)
                    self.detail_tab = "CHUNK"
            elif (ch == curses.KEY_F7 or (ch in (10, 13, getattr(curses, "KEY_ENTER", 343)) and not self.show_help)) and self.view_mode == "REGION" and regions:
                self.selected_rid = regions[self.selected_idx].get("rid")
                self.detail_scroll = 0
                self.chunk_idx = 0
                self.map_cursor = None
                self.follow_player = None
                self.map_zoom = 2
                self.detail_tab = "ENTITY"
                self.view_mode = "DETAIL"
                self.client.set_stream_mode("EXTENSIVE", self.selected_rid, self.map_zoom)
            elif ch in (ord("+"), ord("=")) and self.view_mode == "DETAIL" and self.detail_tab == "MAP":
                if self.map_zoom < 3:
                    self.map_zoom += 1
                    self.client.set_stream_mode("EXTENSIVE", self.selected_rid, self.map_zoom)
            elif ch in (ord("-"), ord("_")) and self.view_mode == "DETAIL" and self.detail_tab == "MAP":
                if self.map_zoom > 1:
                    self.map_zoom -= 1
                    self.client.set_stream_mode("EXTENSIVE", self.selected_rid, self.map_zoom)
            elif ch in (ord("p"), ord("P")) and self.view_mode == "DETAIL" and self.detail_tab == "MAP":
                target_r = next((r for r in regions if r.get("rid") == self.selected_rid), None)
                plrs = list(target_r.get("players", [])) if target_r else []
                if not plrs:
                    self.follow_player = None
                elif self.follow_player not in plrs:
                    self.follow_player = itemgetter(0)(plrs)
                else:
                    nxt = plrs.index(self.follow_player) + 1
                    self.follow_player = plrs[nxt] if nxt < len(plrs) else None
            elif ch in (9, ord("m"), ord("M"), ord("c"), ord("C")) and self.view_mode == "DETAIL":
                tabs = ["ENTITY", "PLAYERS", "MAP", "CHUNK"]
                self.detail_tab = tabs[(tabs.index(self.detail_tab) + 1) % len(tabs)]
                self.detail_scroll = 0
            elif ch in (ord("t"), ord("T")) and self.view_mode == "DETAIL" and self.detail_tab in ("MAP", "CHUNK"):
                raw_cd = snap.get("chunks_detail", [])
                t_list = []
                for item in raw_cd:
                    if isinstance(item, list) and len(item) >= 7:
                        cx, cz, y, tc, ent, tile, score = itemgetter(0, 1, 2, 3, 4, 5, 6)(item); cx, cz, y, ent, tile, score = int(cx), int(cz), int(y), int(ent), int(tile), int(score)
                        t_list.append({"cx": cx, "cz": cz, "bx": (cx << 4) + 8, "y": y, "bz": (cz << 4) + 8, "t": tc, "ent": ent, "tile": tile, "score": score})
                    elif isinstance(item, dict):
                        t_list.append(item)
                self._sort_chunks(t_list)
                sel_ck = None
                if self.detail_tab == "CHUNK" and 0 <= self.chunk_idx < len(t_list):
                    sel_ck = t_list[self.chunk_idx]
                elif self.detail_tab == "MAP" and self.map_cursor:
                    sel_ck = next((c for c in t_list if (int(c["cx"]), int(c["cz"])) == self.map_cursor), None)
                target_r = next((r for r in regions if r.get("rid") == self.selected_rid), None)
                if not sel_ck and self.detail_tab == "MAP" and self.map_cursor:
                    mcx, mcz = self.map_cursor
                    sel_ck = {"bx": (mcx << 4) + 8, "y": 90, "bz": (mcz << 4) + 8}
                if sel_ck and target_r:
                    w_key = target_r.get("world", "minecraft:overworld")
                    bx, by, bz = sel_ck["bx"], sel_ck.get("y", 80) + 2, sel_ck["bz"]
                    tp_cmd = f"/execute in {w_key} run tp @s {bx} {by} {bz}"
                    b64_cmd = base64.b64encode(tp_cmd.encode("utf-8")).decode("ascii")
                    # 临时退出 curses 全屏，将传送指令直接输出到 SSH 终端标准输出
                    curses.def_prog_mode()
                    curses.endwin()
                    sys.stdout.write(f"\033]52;c;{b64_cmd}\a\n")
                    sys.stdout.write("============================================================\n")
                    sys.stdout.write(f"{tp_cmd}\n")
                    sys.stdout.write("============================================================\n")
                    sys.stdout.write("Press ENTER to return to Folia-htop... ")
                    sys.stdout.flush()
                    try:
                        sys.stdin.readline()
                    except Exception:
                        pass
                    curses.reset_prog_mode()
                    stdscr.refresh()
            elif ch == curses.KEY_F8 and self.view_mode == "DETAIL":
                self.view_mode = "REGION"; self.client.latest_snapshot.pop("chunks_detail", None)
                self.client.set_stream_mode("NONE", -1, self.map_zoom, self.query_term)
            elif ch == curses.KEY_F9:
                cmd = self._prompt_input(stdscr, "RCON (O:FullOut)")
                if cmd:
                    self.client.exec_command(cmd)
            elif ch in (curses.KEY_UP, ord("k"), ord("K")):
                if self.view_mode == "DETAIL" and self.detail_tab == "MAP" and self.map_cursor:
                    cur_cx, cur_cz = self.map_cursor; self.map_cursor = (cur_cx, cur_cz - 1); self.follow_player = None
                elif self.view_mode == "DETAIL" and self.detail_tab == "CHUNK":
                    self.chunk_idx = max(0, self.chunk_idx - 1); self.chunk_moved = True
                elif self.view_mode == "DETAIL":
                    self.detail_scroll = max(0, self.detail_scroll - 1)
                else:
                    self.selected_idx = max(0, self.selected_idx - 1)
            elif ch in (curses.KEY_DOWN, ord("j"), ord("J")):
                if self.view_mode == "DETAIL" and self.detail_tab == "MAP" and self.map_cursor:
                    cur_cx, cur_cz = self.map_cursor; self.map_cursor = (cur_cx, cur_cz + 1); self.follow_player = None
                elif self.view_mode == "DETAIL" and self.detail_tab == "CHUNK":
                    self.chunk_idx += 1; self.chunk_moved = True
                elif self.view_mode == "DETAIL":
                    self.detail_scroll += 1
                else:
                    self.selected_idx += 1
            elif ch == curses.KEY_PPAGE:
                if self.view_mode == "DETAIL" and self.detail_tab == "CHUNK":
                    self.chunk_idx = max(0, self.chunk_idx - 15)
                    self.chunk_moved = True
                elif self.view_mode == "DETAIL":
                    self.detail_scroll = max(0, self.detail_scroll - 15)
                else:
                    self.selected_idx = max(0, self.selected_idx - 15)
            elif ch == curses.KEY_NPAGE:
                if self.view_mode == "DETAIL" and self.detail_tab == "CHUNK":
                    self.chunk_idx += 15
                    self.chunk_moved = True
                elif self.view_mode == "DETAIL":
                    self.detail_scroll += 15
                else:
                    self.selected_idx += 15
            elif ch in (curses.KEY_LEFT, ord("h"), ord("H")):
                if self.view_mode == "DETAIL" and self.detail_tab == "MAP" and self.map_cursor:
                    cur_cx, cur_cz = self.map_cursor; self.map_cursor = (cur_cx - 1, cur_cz); self.follow_player = None
                else:
                    self.h_scroll = max(0, self.h_scroll - 4)
            elif ch in (curses.KEY_RIGHT, ord("l"), ord("L")):
                if self.view_mode == "DETAIL" and self.detail_tab == "MAP" and self.map_cursor:
                    cur_cx, cur_cz = self.map_cursor; self.map_cursor = (cur_cx + 1, cur_cz); self.follow_player = None
                else:
                    self.h_scroll += 4
            elif ch in (curses.KEY_HOME, ord("0")):
                self.h_scroll = 0

def main() -> None:
    parser = argparse.ArgumentParser(description="Folia-htop TUI", add_help=False)
    parser.add_argument("--help", action="help")
    parser.add_argument("target", nargs="?")
    parser.add_argument("-h", "--host", dest="host", default="127.0.0.1")
    parser.add_argument("-P", "--port", dest="port", type=int, default=None)
    parser.add_argument("-p", "--password", dest="password", required=True)
    args = parser.parse_args()

    raw_host = args.target if args.target else args.host
    host, port = raw_host, (args.port if args.port is not None else 25585)
    if ":" in raw_host and not raw_host.startswith("["):
        h_part, p_part = raw_host.rsplit(":", 1)
        host = h_part or "127.0.0.1"
        if args.port is None:
            port = int(p_part)

    client = ExtendedRconClient(host, port, args.password)
    print(f"Connecting to {host}:{port} ...")
    try:
        client.connect()
    except Exception as e:
        print(f"Connection failed: {e}")
        raise SystemExit(1)
    try:
        curses.wrapper(FoliaHtopTUI(client).run)
    except KeyboardInterrupt:
        pass
    finally:
        client.close()

if __name__ == "__main__":
    main()
