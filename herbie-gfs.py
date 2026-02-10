from herbie import Herbie
import pandas as pd
from pathlib import Path

# =========================
# CONFIGURAÇÕES
# =========================
start_date = "2024-05-14 00:00"      # Início (ciclo 00Z por dia)
end_date   = "2024-05-30 00:00"      # Fim    (ciclo 00Z por dia)
model      = "gfs"                   # Modelo
product    = "pgrb2.0p25"            # Produto do GFS (0.25°)
save_dir   = "/home/regis/WORKDISK/GFS/"
overwrite  = True                    # Sobrescreve arquivos existentes
verbose    = True                    # Log detalhado do Herbie

# Forecasts: f000..f021 (3/3 h => 0,3,6,...,21)
forecast_hours = list(range(0, 24, 3))

# =========================
# PREPARO
# =========================
Path(save_dir).mkdir(parents=True, exist_ok=True)

# Normaliza datas e cria um range de datas somente nos ciclos 00Z (freq=24H)
start_ts = pd.to_datetime(start_date)  # assume local; GFS é UTC, mas Herbie aceita timestamp "naive"
end_ts   = pd.to_datetime(end_date)

# Garante que as horas estão em 00Z (caso alguém passe 06/12/18 sem querer)
start_ts = start_ts.replace(hour=0, minute=0, second=0, microsecond=0)
end_ts   = end_ts.replace(hour=0, minute=0, second=0, microsecond=0)

cycles = pd.date_range(start=start_ts, end=end_ts, freq="24H")

# =========================
# DOWNLOAD
# =========================
total_ok = 0
total_fail = 0

for cycle in cycles:
    cycle_str = cycle.strftime("%Y-%m-%d %H:%M")
    print(f"\n=== Ciclo {cycle_str} ({model}/{product}) ===")

    for fxx in forecast_hours:
        try:
            H = Herbie(
                cycle_str,
                model=model,
                product=product,
                fxx=fxx,
                save_dir=save_dir,
                overwrite=overwrite,
                verbose=verbose,
            )

            local_path = H.download()  # retorna Path do arquivo salvo (ou None se falhar)
            if local_path is None:
                print(f"[AVISO] Não encontrado ou falhou: ciclo {cycle_str} f{fxx:03d}")
                total_fail += 1
            else:
                print(f"[OK] {cycle_str} f{fxx:03d} salvo em: {local_path}")
                total_ok += 1

        except Exception as e:
            print(f"[ERRO] {cycle_str} f{fxx:03d}: {e}")
            total_fail += 1

print("\n=========================")
print(f"Concluído. Sucessos: {total_ok} | Falhas: {total_fail}")
print("=========================")
