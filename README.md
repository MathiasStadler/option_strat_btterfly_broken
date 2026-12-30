# option_strat_btterfly_broken

Plotly-Dash Dashboard (Look & Feel wie /home/hermes/stock-dashboard/dashboard_ticker.py) mit:

- Vollstaendiger Yahoo-Finance Optionen-Kette (alle Expiries, Calls + Puts) ueber yfinance
- Delta & Gamma je Kontrakt via Black-Scholes (fehlen in den Yahoo-Daten)
- Tab 1: Optionen-Kette (Calls-/Puts-Tabellen + Preis/IV- & Delta/Gamma-Charts)
- Tab 2: Put Broken Wing Butterfly Scan (+1 Put K_high / -2 Puts K_mid / +1 Put K_low)
  mit numerischem Payoff, Breakevens und R/R-Sortierung
- Tab 3: Double Butterfly Scan (Put-Butterfly Zentrum unter Spot + Call-Butterfly Zentrum ueber Spot),
  Fluegelbreiten in Strike-Schritten waehlbar, Payoff-Chart, Tabellen-Scan, Info-Box mit
  Net Debit/Credit, Max Profit, Max Loss, Breakevens, Chance of Profit (lognormal)
- Transaktionskosten (Tab 2 + Tab 3): Felder fuer Anzahl Optionen zum Eröffnen/Schließen,
  Kosten je Option-Transaktion ($) und Checkbox „Transaktionskosten berücksichtigen".
  Ist die Checkbox aktiv, werden (Eröffnung + Schließung) × Kosten vom Payoff abgezogen -
  Max Profit/Max Loss, Breakevens und Chance of Profit beziehen sich auf die kostenbereinigte Kurve.
  Die Leg-Tabellen zeigen die gefundenen Optionen im Format der Optionen-Kette
  (Calls links | STRIKE mittig | Puts rechts).

## Start
    cd /home/hermes/option_strat_btterfly_broken
    .venv/bin/python3 main.py
    # http://localhost:8053


##  which pid used port 8053
sudo ss -lptn 'sport = :8053'