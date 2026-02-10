#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
from pathlib import Path
from datetime import timedelta
import subprocess
import shlex
import pandas as pd
from herbie import Herbie

STD_PRESSURE_LEVELS = "1000|925|850|700|600|500|400|300|250|200|150|100"
# Regex para HERBIE (Python / .idx)
REGEX_PY = (
    r"(?i)"
    r":PRMSL:mean sea level:"
    r"|:(?:TMP|SPFH):2 m above ground:"
    r"|:(?:UGRD|VGRD):10 m above ground:"
    r"|:(?:TMP|HGT|UGRD|VGRD|SPFH|RH):(?:1000|925|850|700|600|500|400|300|250|200|150|100)\s*mb:"
)

# Regex para WGRIB2 (POSIX simples)
REGEX_WGRIB2 = (
    ":PRMSL:mean sea level:"
    "|:TMP:2 m above ground:"
    "|:SPFH:2 m above ground:"
    "|:UGRD:10 m above ground:"
    "|:VGRD:10 m above ground:"
    "|:TMP:[0-9.]* mb:"
    "|:HGT:[0-9.]* mb:"
    "|:UGRD:[0-9.]* mb:"
    "|:VGRD:[0-9.]* mb:"
    "|:SPFH:[0-9.]* mb:"
    "|:RH:[0-9.]* mb:"
)



def build_regex(level_mode: str, include_rh: bool) -> str:
    three_d_vars = "TMP|HGT|UGRD|VGRD|SPFH"
    if include_rh:
        three_d_vars += "|RH"
    if level_mode == "standard":
        press_level = rf"(?:{STD_PRESSURE_LEVELS})\s*mb"
    else:
        press_level = r"[0-9.]+\s*mb"

    # regex não-capturante (OR) compatível com .idx e com wgrib2 -match
    pat = (
        r"(?i)"
        r":PRMSL:mean sea level:"
        r"|:(?:TMP|SPFH):2 m above ground:"
        r"|:(?:UGRD|VGRD):10 m above ground:"
        rf"|:(?:{three_d_vars}):{press_level}:"
        r"|:TMP:surface:"
        r"|:SST:"
        r"|:ICEC:"
        r"|:(?:WEASD|SNOD|LAND):"
        r"|:(?:TSOIL|SOILW):.*below ground:"
    )
    return pat

def parse_args():
    p = argparse.ArgumentParser(
        description="Baixa só variáveis necessárias para WRF/MPAS do GFS pgrb2.0p25 (Herbie + wgrib2)."
    )
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--cycle-step", type=int, default=24, help="24=00Z/dia; 6=00/06/12/18Z")
    p.add_argument("--fxx", nargs="+", type=int, default=[0,3,6,9,12,15,18,21])
    p.add_argument("--product", default="pgrb2.0p25")
    p.add_argument("--save-dir", required=True)
    p.add_argument("--preset", choices=["wrf_mpas_full", "wrf_mpas_min"], default="wrf_mpas_full")
    p.add_argument("--levels", choices=["standard","all"], default="standard")
    p.add_argument("--method", choices=["remote","local"], default="local",
                   help="remote=subset via .idx (muitos ranges); local=baixa full e recorta com wgrib2 [recomendado]")
    p.add_argument("--source", choices=["aws","nomads","google","azure"], default="aws",
                   help="Fonte prioritária de download (fixa a 1ª da lista).")
    p.add_argument("--overwrite", action="store_true")
    p.add_argument("--keep-full", action="store_true", help="No modo local, mantém o GRIB completo.")
    p.add_argument("--quiet", action="store_true")
    p.add_argument("--dry-run", action="store_true")
    return p.parse_args()

def make_cycles(start_ts, end_ts, step_h):
    start_ts = pd.to_datetime(start_ts).replace(minute=0, second=0, microsecond=0)
    end_ts   = pd.to_datetime(end_ts).replace(minute=0, second=0, microsecond=0)
    t = start_ts
    step = timedelta(hours=step_h)
    out = []
    while t <= end_ts:
        out.append(t)
        t += step
    return out

def run(cmd):
    return subprocess.run(shlex.split(cmd), capture_output=True, text=True)

def subset_local_with_wgrib2(full_path: Path, regex: str, out_path: Path) -> bool:
    # -s para inventário no stdout; -match "<regex>"; -grib <out>
    # OR grande funciona: wgrib2 aplica o regex como um todo.
    cmd = f'wgrib2 "{full_path}" -match "{regex}" -grib "{out_path}"'
    r = run(cmd)
    if r.returncode != 0:
        print("[ERRO] wgrib2 subset falhou:", r.stderr.strip())
        return False
    return True

def main():
    a = parse_args()
    save_dir = Path(a.save_dir); save_dir.mkdir(parents=True, exist_ok=True)

    include_rh = (a.preset == "wrf_mpas_full")
    regex = build_regex(a.levels, include_rh)

    # prioridade de fonte: fixa a escolhida primeiro
    prio = [a.source]
    for s in ["aws","nomads","google","azure"]:
        if s not in prio:
            prio.append(s)

    cycles = make_cycles(a.start, a.end, a.cycle_step)

    total_ok = total_fail = 0

    for cyc in cycles:
        cyc_str = pd.to_datetime(cyc).strftime("%Y-%m-%d %H:%M")
        print(f"\n=== Ciclo {cyc_str} — {a.product} — {a.preset}/{a.levels} — method={a.method} source={a.source} ===")

        for fxx in a.fxx:
            H = Herbie(
                cyc_str,
                model="gfs",
                product=a.product,
                fxx=fxx,
                save_dir=str(save_dir),
                overwrite=a.overwrite,
                verbose=not a.quiet,
                priority=prio,
            )

            # DRY-RUN: só conta matches
            if a.dry_run:
                try:
                    inv = H.inventory()
                    nmatch = len(H.inventory(regex)) if inv is not None else 0
                    print(f"[DRY-RUN] {cyc_str} f{fxx:03d}: idx={len(inv) if inv is not None else 0} | matches={nmatch}")
                except Exception as e:
                    print(f"[DRY-RUN] {cyc_str} f{fxx:03d}: erro lendo idx: {e}")
                continue

            try:
                if a.method == "remote":
                    # subset remoto via .idx
                    inv = H.inventory()
                    if inv is None or len(inv) == 0:
                        print(f"[AVISO] {cyc_str} f{fxx:03d}: .idx indisponível; pulando (remote).")
                        total_fail += 1
                        continue

                    nmatch = len(H.inventory(regex) or [])
                    if nmatch == 0:
                        print(f"[AVISO] {cyc_str} f{fxx:03d}: regex não casou no .idx; pulando (remote).")
                        total_fail += 1
                        continue

                    subset_path = H.download(regex)
                    if subset_path is None:
                        print(f"[FALHA] {cyc_str} f{fxx:03d}: download vazio (remote).")
                        total_fail += 1
                    else:
                        print(f"[OK] {cyc_str} f{fxx:03d} → {subset_path}")
                        total_ok += 1

                else:
                    # method == local: baixa full e recorta com wgrib2
                    full_path = H.download()  # GRIB inteiro
                    if full_path is None:
                        print(f"[FALHA] {cyc_str} f{fxx:03d}: download vazio (full).")
                        total_fail += 1
                        continue

                    # nome do subset
                    out_name = f"subset_{full_path.name}"
                    out_path = full_path.with_name(out_name)

                    #ok = subset_local_with_wgrib2(full_path, regex, out_path)
                    ok = subset_local_with_wgrib2(full_path, REGEX_WGRIB2, out_path)


                    if not ok or not out_path.exists() or out_path.stat().st_size == 0:
                        print(f"[FALHA] {cyc_str} f{fxx:03d}: subset local falhou.")
                        total_fail += 1
                        continue

                    print(f"[OK] {cyc_str} f{fxx:03d} → {out_path}")

                    if not a.keep_full:
                        try:
                            full_path.unlink()
                            print(f"[LIMPEZA] removido full: {full_path.name}")
                        except Exception:
                            pass

                    total_ok += 1

            except Exception as e:
                print(f"[ERRO] {cyc_str} f{fxx:03d}: {e}")
                total_fail += 1

    print("\n=========================")
    print(f"Concluído. Sucessos: {total_ok} | Falhas: {total_fail}")
    print("=========================")

if __name__ == "__main__":
    main()
