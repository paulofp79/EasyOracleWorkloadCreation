from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request

from .. import __version__
from .. import validators as v
from ..ops.envcheck import run_env_check
from .session import session_secrets
from .deps import db, settings

router = APIRouter(prefix="/api", tags=["environment"])


@router.get("/health")
def health(request: Request):
    s = settings(request)
    return {"status": "ok", "version": __version__, "mode": s.mode}


@router.get("/env-check")
async def env_check(request: Request, profile_id: int | None = None):
    d = db(request)
    profile = d.get_profile(profile_id) if profile_id is not None else d.active_profile()
    if profile is None:
        raise HTTPException(404, "profile not found")
    result = await run_env_check(settings(request), v.profile_params(profile),
                                 session_secrets(request).get("sys_password"))
    result["profile"] = {"id": profile["id"], "name": profile["name"]}
    return result


@router.get("/workloads")
def workloads_list(request: Request, profile_id: int | None = None):
    """Swingbench workloads (config XMLs) and what each needs, with what this host has for the profile: whether
    the XML exists, its schema user and transaction short names, and which wizards are in swingbench/bin."""
    from pathlib import Path

    from .. import workloads as wl
    from ..swingconfig import ConfigError, read_config

    d = db(request)
    profile = d.get_profile(profile_id) if profile_id is not None else d.active_profile()
    if profile is None:
        raise HTTPException(404, "profile not found")
    params = v.profile_params(profile)
    out = []
    for w in wl.CATALOG:
        item = wl.public(w)
        path = wl.config_path(w.id, params)
        item.update({"path": path, "present": False, "xml_user": None, "short_names": [], "xml_error": None,
                     "xml_matches": None})
        if Path(path).is_file():
            item["present"] = True
            try:
                cfg = read_config(path)
                item.update({"xml_user": cfg.user_name or None, "short_names": cfg.short_names,
                             "xml_matches": cfg.matches(w.id) if w.packages else None})
            except ConfigError as exc:
                item["xml_error"] = str(exc)
        out.append(item)
    bin_dir = Path(str(params.get("charbench_path") or "/home/oracle/swingbench/bin/charbench")).parent
    try:
        wizards = sorted(p.name for p in bin_dir.iterdir() if p.name.endswith("wizard") and p.is_file())
    except OSError:
        wizards = []
    return {"workloads": out, "bin_dir": str(bin_dir), "wizards": wizards}
