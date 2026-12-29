# option_strat_btterfly_broken

Plotly-Dash Dashboard (Look & Feel wie /home/hermes/stock-dashboard/dashboard_ticker.py) mit:

- Vollstaendiger Yahoo-Finance Optionen-Kette (alle Expiries, Calls + Puts) ueber yfinance
- Delta & Gamma je Kontrakt via Black-Scholes (fehlen in den Yahoo-Daten)
- Tab 1: Optionen-Kette (Calls-/Puts-Tabellen + Preis/IV- & Delta/Gamma-Charts)
- Tab 2: Put Broken Wing Butterfly Scan (+1 Put K_high / -2 Puts K_mid / +1 Put K_low)
  mit numerischem Payoff, Breakevens und R/R-Sortierung

## Start
    cd /home/hermes/option_strat_btterfly_broken
    .venv/bin/python3 main.py
    # http://localhost:8053
