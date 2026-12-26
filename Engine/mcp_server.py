#!/usr/bin/env python3
"""
mcp_server.py - Editor Lo v3.1 Lightweight Local MCP Server (Pure Python Stdlib, JSON-RPC 2.0 over stdio).

Allows Antigravity, Claude Code, Cursor, or Codex to inspect and directly edit Editor Lo timelines
(list segments, lock/unlock scenes, trim, delete unlocked scenes, edit subtitles, run QC Gate)
without manual JSON copy/paste!

Usage (configured in MCP client):
  python Engine/mcp_server.py
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

_ENGINE_DIR = Path(__file__).resolve().parent
if str(_ENGINE_DIR) not in sys.path:
    sys.path.insert(0, str(_ENGINE_DIR))

from platform_compat import get_caedit_data_root  # noqa: E402
from gemini_director_v3 import apply_deterministic_qc_gate  # noqa: E402

MCP_PROTOCOL_VERSION = "2024-11-05"
SERVER_INFO = {"name": "editor-lo-mcp", "version": "3.1.0"}


def get_active_plan_file() -> Path:
    env_p = os.environ.get("EDITORLO_ACTIVE_PLAN", "").strip()
    if env_p:
        return Path(env_p)
    return get_caedit_data_root() / "active_timeline_plan.json"


def _load_plan(plan_path: Optional[str] = None) -> tuple[Path, Dict[str, Any]]:
    p = Path(plan_path) if plan_path else get_active_plan_file()
    if not p.is_file():
        raise FileNotFoundError(
            f"Chưa tìm thấy file timeline hoạt động tại {p}. Hãy mở Editor Lỏ Desktop và dựng hoặc nạp kịch bản trước."
        )
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("timeline"), dict):
        raise ValueError("File timeline không hợp lệ (thiếu trường 'timeline').")
    return p, data


def _save_plan(p: Path, plan: Dict[str, Any]) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")


def _repack_arolls(plan: Dict[str, Any]) -> int:
    tl = plan.get("timeline") or {}
    vsegs = tl.get("video_segments") or []
    cursor = 0
    for seg in vsegs:
        if str(seg.get("track") or "a_roll").lower() != "b_roll":
            spd = max(0.25, float(seg.get("speed") or 1.0))
            dur = max(350, int(round((int(seg.get("out_ms") or 0) - int(seg.get("in_ms") or 0)) / spd)))
            seg["timeline_start_ms"] = cursor
            cursor += dur
    return cursor


TOOLS_SCHEMA: List[Dict[str, Any]] = [
    {
        "name": "get_active_project",
        "description": "Get summary metadata of the active Editor Lo timeline (project name, aspect ratio, counts, locked scenes, total duration).",
        "inputSchema": {
            "type": "object",
            "properties": {"plan_path": {"type": "string", "description": "Optional path to a specific director_plan_*.json file."}},
        },
    },
    {
        "name": "list_segments",
        "description": "List all video segments (A-Roll & B-Roll) and text segments with their 1-based index, timestamps, lock status, and filenames.",
        "inputSchema": {
            "type": "object",
            "properties": {"plan_path": {"type": "string"}},
        },
    },
    {
        "name": "lock_segment",
        "description": "Lock or unlock a video segment (1-based index) so AI edits never overwrite manually approved cuts.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "description": "1-based index in video_segments"},
                "locked": {"type": "boolean", "description": "true to lock, false to unlock"},
                "plan_path": {"type": "string"},
            },
            "required": ["index", "locked"],
        },
    },
    {
        "name": "trim_segment",
        "description": "Trim an unlocked video segment's in_ms and out_ms safely and repack contiguous A-Roll timestamps.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "description": "1-based index in video_segments"},
                "in_ms": {"type": "integer"},
                "out_ms": {"type": "integer"},
                "plan_path": {"type": "string"},
            },
            "required": ["index", "in_ms", "out_ms"],
        },
    },
    {
        "name": "delete_segment",
        "description": "Delete an unlocked video segment by 1-based index and repack the timeline. Refuses if the segment is locked.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "description": "1-based index in video_segments"},
                "plan_path": {"type": "string"},
            },
            "required": ["index"],
        },
    },
    {
        "name": "update_subtitle",
        "description": "Update text or timing of a subtitle/callout entry in text_segments by 1-based index.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "index": {"type": "integer", "description": "1-based index in text_segments"},
                "text": {"type": "string"},
                "start_ms": {"type": "integer"},
                "end_ms": {"type": "integer"},
                "plan_path": {"type": "string"},
            },
            "required": ["index", "text"],
        },
    },
    {
        "name": "run_qc_gate",
        "description": "Run Editor Lo Deterministic Editorial QC Gate on the active timeline (clamps durations, drops <450ms glitches, deduplicates B-Roll, fixes text overlaps) while respecting locked scenes.",
        "inputSchema": {
            "type": "object",
            "properties": {"plan_path": {"type": "string"}},
        },
    },
    {
        "name": "run_smart_edit",
        "description": "Run Editor Lo Smart Edit Engine. If analysis_path is given, builds a fresh story-driven plan offline from analysis_*.json; otherwise refines the active timeline with logical guardrails (best-take dedup, word-boundary snap, Hook/CTA/Live-Demo B-Roll protection, SFX cooldown).",
        "inputSchema": {
            "type": "object",
            "properties": {
                "analysis_path": {"type": "string", "description": "Optional path to Analysis_Cache/analysis_*.json to build from scratch."},
                "mode": {"type": "string", "description": "Editing mode: review | vlog | recap | food_silent | salon."},
                "plan_path": {"type": "string", "description": "Optional target plan JSON path."},
            },
        },
    },
    {
        "name": "get_editorial_receipt",
        "description": "Return the explainable Editorial Receipt (0-100 logic score, breakdown, per-cut reasons, and dropped takes) for the active timeline.",
        "inputSchema": {
            "type": "object",
            "properties": {"plan_path": {"type": "string"}},
        },
    },
    {
        "name": "run_auto_qc",
        "description": "Run full pre-export Auto-QC (Vietnamese dead-weight fillers/repeat takes, micro-cuts, clipped words, hook dead-air, FPS/VFR) without modifying the timeline.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_dir": {"type": "string", "description": "Optional footage folder path for media probing."},
                "plan_path": {"type": "string"},
            },
        },
    },
    {
        "name": "auto_fix_qc",
        "description": "Automatically fix detected Auto-QC issues (dead-weight fillers, repeat takes, micro-cuts, breath padding, hook trim, keywords) and save the active timeline.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "source_dir": {"type": "string"},
                "plan_path": {"type": "string"},
            },
        },
    },
]


def dispatch_tool(name: str, args: Dict[str, Any]) -> Dict[str, Any]:
    plan_path = args.get("plan_path")

    # run_smart_edit can create a brand-new active plan from analysis_path even if no plan exists yet
    if name == "run_smart_edit":
        from smart_editor import build_smart_plan, refine_director_plan
        analysis_raw = str(args.get("analysis_path") or "").strip()
        mode = str(args.get("mode") or "review").strip().lower()
        target_p = Path(plan_path) if plan_path else get_active_plan_file()
        if analysis_raw:
            ap = Path(analysis_raw)
            if not ap.is_file():
                raise FileNotFoundError(f"Không tìm thấy file phân tích: {ap}")
            adata = json.loads(ap.read_text(encoding="utf-8"))
            built = build_smart_plan(adata, mode=mode)
            _save_plan(target_p, built)
            rec = built.get("editorial_receipt") or {}
            return {
                "ok": True,
                "plan_file": str(target_p),
                "logic_score": rec.get("logic_score"),
                "summary_vi": rec.get("summary_vi", ""),
                "cuts_count": len(rec.get("cuts") or []),
                "dropped_count": len(rec.get("dropped") or []),
            }
        p, plan = _load_plan(plan_path)
        refined, meta = refine_director_plan(plan, mode=str(args.get("mode") or plan.get("mode") or "review"))
        _save_plan(p, refined)
        rec = meta.get("receipt") or {}
        return {
            "ok": True,
            "plan_file": str(p),
            "notes": meta.get("notes") or [],
            "logic_score": rec.get("logic_score"),
            "summary_vi": rec.get("summary_vi", ""),
        }

    p, plan = _load_plan(plan_path)
    tl = plan["timeline"]
    vsegs: List[Dict[str, Any]] = tl.get("video_segments") or []
    tsegs: List[Dict[str, Any]] = tl.get("text_segments") or []
    sfxs: List[Dict[str, Any]] = tl.get("sfx_events") or []

    if name == "get_active_project":
        total_ms = _repack_arolls(plan)
        return {
            "plan_file": str(p),
            "project_name": plan.get("project_name", "EditorLo_Project"),
            "aspect_ratio": plan.get("project_aspect_ratio", "9:16"),
            "mode": plan.get("mode", "review"),
            "total_duration_sec": round(total_ms / 1000.0, 2),
            "a_roll_count": sum(1 for v in vsegs if str(v.get("track") or "a_roll") != "b_roll"),
            "b_roll_count": sum(1 for v in vsegs if str(v.get("track") or "") == "b_roll"),
            "locked_count": sum(1 for v in vsegs if v.get("locked")),
            "text_count": len(tsegs),
            "sfx_count": len(sfxs),
            "logic_score": (plan.get("editorial_receipt") or {}).get("logic_score"),
        }

    if name == "list_segments":
        return {
            "video_segments": [
                {
                    "index": i + 1,
                    "track": v.get("track", "a_roll"),
                    "story_role": v.get("story_role", ""),
                    "locked": bool(v.get("locked")),
                    "file": Path(str(v.get("file_path") or "")).name,
                    "in_ms": int(v.get("in_ms") or 0),
                    "out_ms": int(v.get("out_ms") or 0),
                    "timeline_start_ms": int(v.get("timeline_start_ms") or 0),
                    "speed": float(v.get("speed") or 1.0),
                    "edit_reason": str(v.get("edit_reason") or ""),
                }
                for i, v in enumerate(vsegs)
            ],
            "text_segments": [
                {
                    "index": i + 1,
                    "text": str(t.get("text") or ""),
                    "start_ms": int(t.get("start_ms") or t.get("timeline_start_ms") or 0),
                    "end_ms": int(t.get("end_ms") or 0),
                    "archetype": str(t.get("archetype") or ""),
                }
                for i, t in enumerate(tsegs)
            ],
        }

    if name == "lock_segment":
        idx = int(args["index"]) - 1
        if idx < 0 or idx >= len(vsegs):
            raise IndexError(f"Segment index #{idx + 1} out of range (1..{len(vsegs)}).")
        vsegs[idx]["locked"] = bool(args["locked"])
        _save_plan(p, plan)
        return {"ok": True, "index": idx + 1, "locked": vsegs[idx]["locked"]}

    if name == "trim_segment":
        idx = int(args["index"]) - 1
        if idx < 0 or idx >= len(vsegs):
            raise IndexError(f"Segment index #{idx + 1} out of range.")
        if vsegs[idx].get("locked"):
            raise PermissionError(f"Segment #{idx + 1} đang bị khóa (locked=true). Hãy mở khóa trước khi sửa.")
        in_ms = max(0, int(args["in_ms"]))
        out_ms = max(in_ms + 450, int(args["out_ms"]))
        vsegs[idx]["in_ms"] = in_ms
        vsegs[idx]["out_ms"] = out_ms
        total_ms = _repack_arolls(plan)
        _save_plan(p, plan)
        return {"ok": True, "index": idx + 1, "in_ms": in_ms, "out_ms": out_ms, "total_duration_sec": round(total_ms / 1000.0, 2)}

    if name == "delete_segment":
        idx = int(args["index"]) - 1
        if idx < 0 or idx >= len(vsegs):
            raise IndexError(f"Segment index #{idx + 1} out of range.")
        if vsegs[idx].get("locked"):
            raise PermissionError(f"Segment #{idx + 1} đang bị khóa (locked=true). Không thể xóa.")
        removed = vsegs.pop(idx)
        total_ms = _repack_arolls(plan)
        _save_plan(p, plan)
        return {"ok": True, "removed_file": Path(str(removed.get("file_path") or "")).name, "remaining": len(vsegs), "total_duration_sec": round(total_ms / 1000.0, 2)}

    if name == "update_subtitle":
        idx = int(args["index"]) - 1
        if idx < 0 or idx >= len(tsegs):
            raise IndexError(f"Subtitle index #{idx + 1} out of range.")
        tsegs[idx]["text"] = str(args["text"]).strip()
        if args.get("start_ms") is not None:
            tsegs[idx]["start_ms"] = max(0, int(args["start_ms"]))
        if args.get("end_ms") is not None:
            tsegs[idx]["end_ms"] = max(int(tsegs[idx].get("start_ms") or 0) + 400, int(args["end_ms"]))
        _save_plan(p, plan)
        return {"ok": True, "index": idx + 1, "text": tsegs[idx]["text"]}

    if name == "run_qc_gate":
        cleaned, notes = apply_deterministic_qc_gate(plan, analysis_data=None, mode=str(plan.get("mode") or "review"))
        _save_plan(p, cleaned)
        return {"ok": True, "qc_notes": notes}

    if name == "get_editorial_receipt":
        rec = plan.get("editorial_receipt")
        if not isinstance(rec, dict) or rec.get("logic_score") is None:
            from smart_editor import refine_director_plan
            _, meta = refine_director_plan(plan, mode=str(plan.get("mode") or "review"))
            rec = meta.get("receipt") or {}
        return {"ok": True, "receipt": rec}

    if name == "run_auto_qc":
        from editorial_qc import run_timeline_auto_qc
        rep = run_timeline_auto_qc(plan, source_dir=str(args.get("source_dir") or ""))
        return {"ok": True, "score": rep.get("score"), "summary_vi": rep.get("summary_vi"), "fixable_count": rep.get("fixable_count"), "checks": rep.get("checks")}

    if name == "auto_fix_qc":
        from editorial_qc import auto_fix_timeline_qc
        fixed, rep = auto_fix_timeline_qc(plan, source_dir=str(args.get("source_dir") or ""))
        _save_plan(p, fixed)
        return {"ok": True, "score": rep.get("score"), "summary_vi": rep.get("summary_vi"), "plan_file": str(p)}

    raise ValueError(f"Unknown MCP tool: {name}")


def get_mcp_client_config_json(python_exe: str, engine_dir: Path) -> str:
    cfg = {
        "mcpServers": {
            "editor-lo": {
                "command": str(python_exe),
                "args": [str(Path(engine_dir) / "mcp_server.py")],
                "env": {
                    "EDITORLO_ACTIVE_PLAN": str(get_active_plan_file()),
                },
            }
        }
    }
    return json.dumps(cfg, ensure_ascii=False, indent=2)


def _write_rpc(msg: Dict[str, Any]) -> None:
    sys.stdout.write(json.dumps(msg, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def run_stdio_server() -> None:
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req_id = None
        try:
            req = json.loads(line)
            req_id = req.get("id")
            method = str(req.get("method") or "")
            params = req.get("params") or {}

            if method == "initialize":
                _write_rpc({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "protocolVersion": MCP_PROTOCOL_VERSION,
                        "capabilities": {"tools": {}},
                        "serverInfo": SERVER_INFO,
                    },
                })
            elif method in ("notifications/initialized", "notifications/cancelled"):
                continue
            elif method == "tools/list":
                _write_rpc({"jsonrpc": "2.0", "id": req_id, "result": {"tools": TOOLS_SCHEMA}})
            elif method == "tools/call":
                t_name = str(params.get("name") or "")
                t_args = params.get("arguments") or {}
                res_obj = dispatch_tool(t_name, t_args)
                _write_rpc({
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"content": [{"type": "text", "text": json.dumps(res_obj, ensure_ascii=False, indent=2)}]},
                })
            elif req_id is not None:
                _write_rpc({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": f"Method not found: {method}"}})
        except Exception as exc:
            if req_id is not None:
                _write_rpc({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32000, "message": str(exc)}})


if __name__ == "__main__":
    run_stdio_server()
