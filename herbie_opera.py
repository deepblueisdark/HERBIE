#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
from pathlib import Path
from datetime import timedelta
import pandas as pd

from herbie import Herbie


# ============================================================
# REGEX builders (não-capturantes) para WRF/MPAS
# ============================================================

STD_PRESSURE_LEVELS = "1000|925|850|700|600|500|400|300|250|200|150|100"

def build_regex(level_mode: str, include_rh: bool) -> str:
    """
    Monta um regex não-capturante para subset do GFS (pgrb2.0p25),
    compatível com o formato que aparece no .idx (ex.: ':TMP:850 mb:3 hour fcst').
    level_mode: 'standard' ou 'all'
    include_rh: inclui ou não RH nos níveis de pressão
    """
    # Campos 3D (níveis de pressão)
    three_d_vars = "TMP|HGT|UGRD|VGRD|SPFH"
    if include_rh:
        three_d_vars += "|RH"

    if level_mode == "standard":
        # Restringe aos níveis padrão (mais enxuto e geralmente suficiente para WRF/MPAS)
        press_level = rf"(?:{STD_PRESSURE_LEVELS})\s*mb"
    else:
        # Todos os níveis de pressão (mais pesado)
        press_level = r"[0-9.]+\s*mb"

    pat = (
        r"(?i)"
        # MSLP
        r":PRMSL:mean sea level:"
        # 2m (T/Q), 10m (vento)
        r"|:(?:TMP|SPFH):2 m above ground:"
        r"|:(?:UGRD|VGRD):10 m above ground:"
        # 3D em níveis de pressão
        rf"|:(?:{three_d_vars}):{press_level}:"
        # Superfície, SST, gelo, neve/terra, solo
        r"|:TMP:surface:"
        r"|:SST:"
        r"|:ICEC:"
        r"|:(?:WEASD|SNOD|LAND):"
        r"|:(?:TSOIL|SOILW):.*below ground:"
    )
    return pat


# ============================================================
# CLI
# ============================================================

def parse_args():
    p = argparse.ArgumentParser(
        description="Baixa subconjuntos do GFS (pgrb2.0p25) para WRF/MPAS via Herbie (por variável)."
    )
    p.add_argument("--start", required=True, help='Data/hora inicial, ex: "2024-05-25 00:00" (UTC)')
    p.add_argument("--end",   required=True, help='Data/hora final,   ex: "2024-05-25 00:00" (UTC)')
    p.add_argument("--cycle-step", type=int, default=24,
                   help="Passo entre ciclos (h). 24=00Z/dia; 6=00/06/12/18Z. [default: 24]")
    p.add_argument("--fxx", nargs="+", type=int, default=[0,3,6,9,12,15,18,21],
                   help="Lista de lead times (h). Ex: --fxx 0 3 6 9 12 15 18 21")
    p.add_argument("--product", default="pgrb2.0p25", help="Produto GFS. [default: pgrb2.0p25]")
    p.add_argument("--save-dir", required=True, help="Diretório base de saída.")
    p.add_argument("--preset", choices=["wrf_mpas_full", "wrf_mpas_min"], default="wrf_mpas_full",
                   help="Conjunto de variáveis (full inclui RH nos níveis). [default: wrf_mpas_full]")
    p.add_argument("--levels", choices=["standard", "all"], default="standard",
                   help="Níveis de pressão: 'standard' (1000–100 mb) ou 'all'. [default: standard]")
    p.add_argument("--overwrite", action="store_true", help="Sobrescreve arquivos existentes.")
    p.add_argument("--quiet", action="store_true", help="Menos verboso.")
    p.add_argument("--dry-run", action="store_true",
                   help="Não baixa; apenas mostra quantas entradas casariam em cada lead.")
    p.add_argument("--dump-idx", action="store_true",
                   help="Salva o .idx bruto em disco para depuração.")
    return p.parse_args()


# ============================================================
# Utilitários
# ============================================================

def make_cycles(start_ts, end_ts, step_h):
    start_ts = pd.to_datetime(start_ts).replace(minute=0, second=0, microsecond=0)
    end_ts   = pd.to_datetime(end_ts).replace(minute=0, second=0, microsecond=0)
    t = start_ts
    step = timedelta(hours=step_h)
    cycles = []
    while t <= end_ts:
        cycles.append(t)
        t += step
    return cycles


# ============================================================
# Main
# ============================================================

def main():
    a = parse_args()
    outdir = Path(a.save_dir); outdir.mkdir(parents=True, exist_ok=True)

    # preset → construir regex
    include_rh = (a.preset == "wrf_mpas_full")
    pat = build_regex(level_mode=a.levels, include_rh=include_rh)

    # ciclos
    cycles = make_cycles(a.start, a.end, a.cycle_step)

    total_ok = total_fail = 0

    for cyc in cycles:
        cyc_str = pd.to_datetime(cyc).strftime("%Y-%m-%d %H:%M")
        print(f"\n=== Ciclo {cyc_str} — GFS/{a.product} — preset={a.preset} levels={a.levels} ===")

        for fxx in a.fxx:
            H = Herbie(
                cyc_str,
                model="gfs",
                product=a.product,
                fxx=fxx,
                save_dir=str(outdir),
                overwrite=a.overwrite,
                verbose=not a.quiet,
                priority=["nomads", "aws", "google", "azure"],
            )

            # 1) inventário cru — se não tiver, pula (evita baixar full)
            try:
                inv = H.inventory()   # DataFrame com coluna 'search_this'
            except Exception as e:
                print(f"[AVISO] {cyc_str} f{fxx:03d}: sem .idx ({e}). Pulando.")
                total_fail += 1
                continue

            if inv is None or len(inv) == 0:
                print(f"[AVISO] {cyc_str} f{fxx:03d}: .idx vazio. Pulando.")
                total_fail += 1
                continue

            # 2) quantos casam com o regex?
            try:
                inv_match = H.inventory(pat)  # <- API do Herbie: search posicional
                nmatch = 0 if inv_match is None else len(inv_match)
            except Exception:
                inv_match = None
                nmatch = 0

            if nmatch == 0:
                # Mostra amostra do .idx para ajustar, se necessário
                print(f"[AVISO] {cyc_str} f{fxx:03d}: regex não casou. Amostras do .idx:")
                try:
                    print(inv.head(12))
                except Exception:
                    pass
                total_fail += 1
                continue

            if a.dry_run:
                print(f"[DRY-RUN] {cyc_str} f{fxx:03d}: {nmatch} entradas casariam. (nada baixado)")
                if a.dump_idx:
                    dump = outdir / f"idx_{pd.to_datetime(cyc).strftime('%Y%m%d%H')}_f{fxx:03d}.txt"
                    _save_idx(inv, dump)
                continue

            # 3) baixa SOMENTE o subset
            try:
                local_path = H.download(pat)  # <- API do Herbie: search posicional
            except Exception as e:
                print(f"[ERRO] {cyc_str} f{fxx:03d}: falha no download do subset: {e}")
                total_fail += 1
                continue

            if local_path is None:
                print(f"[FALHA] {cyc_str} f{fxx:03d}: retorno vazio (subset).")
                total_fail += 1
            else:
                print(f"[OK] {cyc_str} f{fxx:03d} → {local_path}")
                total_ok += 1

            if a.dump_idx:
                dump = outdir / f"idx_{pd.to_datetime(cyc).strftime('%Y%m%d%H')}_f{fxx:03d}.txt"
                _save_idx(inv, dump)

    print("\n=========================")
    print(f"Concluído. Sucessos: {total_ok} | Falhas: {total_fail}")
    print("=========================")


def _save_idx(inv_df, path: Path):
    try:
        if hasattr(inv_df, "to_csv"):
            inv_df.to_csv(path, index=False)
        else:
            with path.open("w") as f:
                for line in inv_df:
                    f.write(str(line) + "\n")
        print(f"[DEBUG] .idx salvo em {path}")
    except Exception:
        pass


if __name__ == "__main__":
    main()
