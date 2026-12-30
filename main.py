#!/usr/bin/env python3
"""
Optionen-Strategie Dashboard (Broken Wing Butterfly)
- Lädt die VOLLSTAENDIGE Optionen-Kette von finance.yahoo.com (alle Ablaufdaten, Calls+Puts)
- Berechnet Delta und Gamma via Black-Scholes (fehlen in den Yahoo-Daten)
- Layout orientiert an /home/hermes/stock-dashboard/dashboard_ticker.py
"""
import warnings
warnings.filterwarnings('ignore')

import yfinance as yf
import pandas as pd
import numpy as np
import math
import html
from datetime import datetime

from dash import Dash, dcc, html, Input, Output, State
import dash_bootstrap_components as dbc
from dash import dash_table
import plotly.graph_objects as go
from scipy.stats import norm

R_FREE = 0.04  # Fallback risikofreier Zins

# ----------------- Black-Scholes Greeks -----------------
def bs_greeks(S, K, T, r, sigma, opt='call'):
    """Delta und Gamma nach Black-Scholes. sigma als Dezimalzahl (0.30 = 30%)."""
    if T <= 0 or sigma is None or sigma <= 0 or S <= 0 or K <= 0:
        return None, None
    d1 = (math.log(S / K) + (r + 0.5 * sigma ** 2) * T) / (sigma * math.sqrt(T))
    if opt == 'call':
        delta = norm.cdf(d1)
    else:
        delta = norm.cdf(d1) - 1.0
    gamma = norm.pdf(d1) / (S * sigma * math.sqrt(T))
    return delta, gamma

# ----------------- Datenabruf (komplette Kette + Greeks) -----------------
_chain_cache = {}
_meta_cache = {}

def fetch_option_chain_with_greeks(ticker):
    """Komplette Optionen-Kette (alle Expiries) laden, Delta/Gamma je Kontrakt berechnen."""
    if ticker in _chain_cache:
        return _chain_cache[ticker]
    ticker_obj = yf.Ticker(ticker)
    info = ticker_obj.info
    spot = info.get('currentPrice')
    if spot is None:
        hist = ticker_obj.history(period='1d')
        spot = float(hist['Close'].iloc[-1])
    r = info.get('riskFreeRate', R_FREE) or R_FREE

    contracts = []
    expiries = list(ticker_obj.options)
    for exp in expiries:
        try:
            chain = ticker_obj.option_chain(exp)
            T = (datetime.strptime(exp, '%Y-%m-%d') - datetime.now()).total_seconds() / (365.0 * 24 * 3600)
            for right, df in (('CALL', chain.calls), ('PUT', chain.puts)):
                for _, row in df.iterrows():
                    sigma = row['impliedVolatility']
                    if sigma is None or sigma <= 0 or T <= 0:
                        continue
                    delta, gamma = bs_greeks(spot, row['strike'], T, r, sigma, right.lower())
                    mid = (row['bid'] + row['ask']) / 2 if (row['bid'] + row['ask']) > 0 else row['lastPrice']
                    contracts.append({
                        'ticker': ticker, 'expiry': exp, 'right': right,
                        'strike': float(row['strike']),
                        'lastPrice': float(row['lastPrice']),
                        'bid': float(row['bid']), 'ask': float(row['ask']), 'mid': float(mid),
                        'delta': delta, 'gamma': gamma, 'iv': float(sigma),
                        'volume': row['volume'], 'openInterest': row['openInterest'],
                    })
        except Exception:
            continue
    _chain_cache[ticker] = contracts
    _meta_cache[ticker] = {'spot': float(spot), 'r': float(r), 'expiries': expiries}
    return contracts

def get_meta(ticker):
    if ticker not in _meta_cache:
        fetch_option_chain_with_greeks(ticker)
    return _meta_cache.get(ticker, {'spot': None, 'r': R_FREE, 'expiries': []})

# Startup: erstmalige Ladung fuer AAPL (waermt Cache + initiale UI)
initial_data = fetch_option_chain_with_greeks('AAPL')
INITIAL_META = get_meta('AAPL')
INITIAL_EXPIRY_OPTIONS = [{'label': e, 'value': e} for e in INITIAL_META['expiries']]
WING_OPTIONS = [{'label': str(i), 'value': i} for i in range(1, 9)]

# ----------------- App -----------------
app = Dash(__name__, external_stylesheets=[dbc.themes.BOOTSTRAP], suppress_callback_exceptions=True)

def chain_table_columns():
    """TWS-artige kombinierte Tabelle: Calls links (Spalten von der Strike-Spalte aus gespiegelt),
    Strike einmalig in der Mitte, Puts rechts (identische Spaltenreihenfolge)."""
    return [
        {'name': 'Call Gamma', 'id': 'c_gamma'},
        {'name': 'Call Delta', 'id': 'c_delta'},
        {'name': 'Call IV', 'id': 'c_iv'},
        {'name': 'Call OI', 'id': 'c_oi'},
        {'name': 'Call Vol', 'id': 'c_vol'},
        {'name': 'Call Ask', 'id': 'c_ask'},
        {'name': 'Call Bid', 'id': 'c_bid'},
        {'name': 'STRIKE', 'id': 'strike'},
        {'name': 'Put Bid', 'id': 'p_bid'},
        {'name': 'Put Ask', 'id': 'p_ask'},
        {'name': 'Put Vol', 'id': 'p_vol'},
        {'name': 'Put OI', 'id': 'p_oi'},
        {'name': 'Put IV', 'id': 'p_iv'},
        {'name': 'Put Delta', 'id': 'p_delta'},
        {'name': 'Put Gamma', 'id': 'p_gamma'},
    ]

def _safe_int(v):
    """Int-Konvertierung robust gegen None/NaN."""
    try:
        if v is None or (isinstance(v, float) and math.isnan(v)):
            return 0
        return int(v)
    except (TypeError, ValueError):
        return 0


def fmt_chain_rows(contracts):
    rows = []
    for c in contracts:
        rows.append({
            'strike': f"{c['strike']:.2f}",
            'price': f"{c['lastPrice']:.2f}",
            'mid': f"{c['mid']:.2f}",
            'iv': f"{c['iv']*100:.1f}%",
            'delta': f"{c['delta']:.4f}" if c['delta'] is not None else '-',
            'gamma': f"{c['gamma']:.6f}" if c['gamma'] is not None else '-',
            'volume': _safe_int(c['volume']),
            'oi': _safe_int(c['openInterest']),
        })
    return rows


def _fmt_opt(c, key, fmt):
    if c is None:
        return '-'
    v = c.get(key)
    if v is None:
        return '-'
    try:
        if isinstance(v, float) and math.isnan(v):
            return '-'
        return fmt.format(v)
    except (TypeError, ValueError):
        return '-'


def fmt_combined_chain_rows(calls, puts):
    """Kombiniert Calls und Puts je Strike zu einer TWS-artigen Zeile."""
    by_strike = {}
    for c in calls:
        by_strike.setdefault(c['strike'], {})['call'] = c
    for p in puts:
        by_strike.setdefault(p['strike'], {})['put'] = p
    rows = []
    for strike in sorted(by_strike):
        e = by_strike[strike]
        c = e.get('call')
        p = e.get('put')
        rows.append({
            'strike': f"{strike:.2f}",
            'c_bid': _fmt_opt(c, 'bid', '{:.2f}'),
            'c_ask': _fmt_opt(c, 'ask', '{:.2f}'),
            'c_vol': _safe_int(c['volume']) if c else 0,
            'c_oi': _safe_int(c['openInterest']) if c else 0,
            'c_iv': _fmt_opt(c, 'iv', '{:.1%}') if c else '-',
            'c_delta': _fmt_opt(c, 'delta', '{:.4f}'),
            'c_gamma': _fmt_opt(c, 'gamma', '{:.6f}'),
            'p_bid': _fmt_opt(p, 'bid', '{:.2f}'),
            'p_ask': _fmt_opt(p, 'ask', '{:.2f}'),
            'p_vol': _safe_int(p['volume']) if p else 0,
            'p_oi': _safe_int(p['openInterest']) if p else 0,
            'p_iv': _fmt_opt(p, 'iv', '{:.1%}') if p else '-',
            'p_delta': _fmt_opt(p, 'delta', '{:.4f}'),
            'p_gamma': _fmt_opt(p, 'gamma', '{:.6f}'),
        })
    return rows


def legs_chain_rows(contracts, exp_date, legs):
    """Gibt die Legs (Strike -> Leg-Beschriftung) im Format der Optionen-Kette zurueck.
    legs: list of (strike, label), z.B. [(480.0, '+1 Put'), (490.0, '-2 Puts')].
    """
    calls = [c for c in contracts if c['right'] == 'CALL' and c['expiry'] == exp_date]
    puts = [c for c in contracts if c['right'] == 'PUT' and c['expiry'] == exp_date]
    strikes = {round(float(k), 2) for k, _ in legs}
    calls = [c for c in calls if round(float(c['strike']), 2) in strikes]
    puts = [c for c in puts if round(float(c['strike']), 2) in strikes]
    chain = fmt_combined_chain_rows(calls, puts)
    label_by_strike = {round(float(k), 2): lbl for k, lbl in legs}
    for row in chain:
        row['leg'] = label_by_strike.get(round(float(row['strike']), 2), '')
    return chain


app.layout = dbc.Container([
    # Header
    dbc.Row([
        dbc.Col([
            html.H2('Optionen-Strategie Dashboard', className='text-center mb-1'),
            html.P('Komplette Yahoo-Finance Optionen-Kette | Delta & Gamma via Black-Scholes',
                   className='text-center text-muted small'),
        ], width=12),
    ], className='mb-3'),

    # Ticker input row
    dbc.Row([
        dbc.Col([dbc.Label('Ticker Symbol (Yahoo Finance):', html_for='ticker-input', width='auto')], width='auto'),
        dbc.Col([dcc.Input(id='ticker-input', type='text', value='AAPL',
                           placeholder='z.B. AAPL', debounce=True, style={'width': '100%'})], width=3),
        dbc.Col([dbc.Button('Daten aktualisieren', id='btn-refresh', color='primary', className='w-100')], width='auto'),
        dbc.Col([html.Div(id='spot-display', className='text-muted small text-center', children='Aktie: -')],
                 width='auto'),
    ], className='mb-4', align='end'),

    # KPI cards
    dbc.Row(id='kpi-cards', className='mb-4'),

    dbc.Tabs([
        # Tab 1: Optionen-Kette
        dbc.Tab(label='📊 Optionen Kette', tab_id='tab-options', children=[
            dbc.Row([
                dbc.Col([dcc.Dropdown(id='dropdown-expiration', options=INITIAL_EXPIRY_OPTIONS,
                                      value=INITIAL_META['expiries'][0] if INITIAL_META['expiries'] else None,
                                      placeholder='Ablaufdatum', clearable=False)], width=4),
                dbc.Col([dcc.RadioItems(id='radio-call-put',
                                        options=[{'label': ' Calls', 'value': 'CALL'}, {'label': ' Puts', 'value': 'PUT'}],
                                        value='CALL', inline=True)], width=4),
            ], className='mt-3'),
            dbc.Row([
                dbc.Col([dash_table.DataTable(id='table-chain', columns=chain_table_columns(), data=[],
                                               page_size=15, sort_action='native',
                                               style_table={'overflowX': 'auto'},
                                               style_cell={'textAlign': 'center', 'padding': '5px'},
                                               style_header={'fontWeight': 'bold'})], width=12),
            ], className='mt-3 mb-4'),
            dbc.Row([
                dbc.Col([dcc.Graph(id='chart-chain')], width=6),
                dbc.Col([dcc.Graph(id='chart-greeks')], width=6),
            ]),
        ]),

        # Tab 2: Broken Wing Butterfly (Puts)
        dbc.Tab(label='🦋 Butterfly Broken Wing', tab_id='tab-butterfly', children=[
            dbc.Row([
                dbc.Col([dbc.Label('Expiration:', html_for='bw-expiration-dropdown', width='auto'),
                         dcc.Dropdown(id='bw-expiration-dropdown', options=INITIAL_EXPIRY_OPTIONS,
                                      value=INITIAL_META['expiries'][0] if INITIAL_META['expiries'] else None,
                                      placeholder='Expiration', clearable=False)], width=4),
                dbc.Col([dbc.Label('Oberer Flügel (Strikes K_mid -> K_high):', html_for='bw-wing-a-dropdown', width='auto'),
                         dcc.Dropdown(id='bw-wing-a-dropdown', options=WING_OPTIONS, value=2, clearable=False)], width=4),
                dbc.Col([dbc.Label('Unterer Flügel (Strikes K_low -> K_mid):', html_for='bw-wing-b-dropdown', width='auto'),
                         dcc.Dropdown(id='bw-wing-b-dropdown', options=WING_OPTIONS, value=4, clearable=False)], width=4),
            ], className='mt-3'),
            html.P('Struktur: +1 Put K_high | -2 Puts K_mid | +1 Put K_low (Put Broken Wing Butterfly). '
                   'Debit = Mid(K_high) + Mid(K_low) - 2*Mid(K_mid). Scan ueber alle Strikes des Expirys.',
                   className='text-muted small'),
            dbc.Row([
                dbc.Col([dbc.Label('Optionen zum Eröffnen (Anzahl):', html_for='bw-open'),
                         dcc.Input(id='bw-open', type='number', value=4, min=0, step=1, style={'width': '100%'})], width=2),
                dbc.Col([dbc.Label('Optionen zum Schließen (Anzahl):', html_for='bw-close'),
                         dcc.Input(id='bw-close', type='number', value=4, min=0, step=1, style={'width': '100%'})], width=2),
                dbc.Col([dbc.Label('Kosten je Option-Transaktion ($):', html_for='bw-fee'),
                         dcc.Input(id='bw-fee', type='number', value=0.65, min=0, step=0.01, style={'width': '100%'})], width=3),
                dbc.Col([dbc.Checkbox(id='bw-fee-toggle', label='Transaktionskosten berücksichtigen', value=True)],
                        width=4),
            ], className='mt-2 mb-2 align-items-end'),
            dbc.Row([
                dbc.Col([dcc.Graph(id='chart-butterfly')], width=12),
            ], className='mt-3'),
            dbc.Row([
                dbc.Col([dash_table.DataTable(
                    id='table-butterfly',
                    columns=[
                        {'name': 'K Low', 'id': 'k_low'},
                        {'name': 'K Mid', 'id': 'k_mid'},
                        {'name': 'K High', 'id': 'k_high'},
                        {'name': 'Upper Wing', 'id': 'wing_up'},
                        {'name': 'Lower Wing', 'id': 'wing_low'},
                        {'name': 'Debit', 'id': 'debit'},
                        {'name': 'Max Profit', 'id': 'max_profit'},
                        {'name': 'Max Loss', 'id': 'max_loss'},
                        {'name': 'BE Low', 'id': 'be_low'},
                        {'name': 'BE High', 'id': 'be_high'},
                        {'name': 'R/R', 'id': 'rr'},
                    ],
                    data=[], page_size=15, sort_action='native',
                    style_table={'overflowX': 'auto'},
                    style_cell={'textAlign': 'left', 'padding': '5px'},
                    style_header={'fontWeight': 'bold'})], width=12),
            ], className='mt-3'),
            dbc.Row([
                dbc.Col([html.H5('Gefundene Optionen (beste Strategie)', className='mt-3'),
                         dash_table.DataTable(
                             id='table-butterfly-legs',
                             columns=[{'name': 'Leg', 'id': 'leg'}] + chain_table_columns(),
                             data=[], page_size=10,
                             style_table={'overflowX': 'auto'},
                             style_cell={'textAlign': 'center', 'padding': '5px'},
                             style_header={'fontWeight': 'bold'})], width=12),
            ], className='mt-2'),
        ]),
        dbc.Tab(label='🦋🦋 Double Butterfly', tab_id='tab-double', children=[
            dbc.Row([
                dbc.Col([dbc.Label('Expiration:', html_for='db-expiration-dropdown', width='auto'),
                         dcc.Dropdown(id='db-expiration-dropdown', options=INITIAL_EXPIRY_OPTIONS,
                                      value=INITIAL_META['expiries'][0] if INITIAL_META['expiries'] else None,
                                      placeholder='Expiration', clearable=False)], width=4),
                dbc.Col([dbc.Label('Put-Flügel Breite (Strikes):', html_for='db-wing-put-dropdown', width='auto'),
                         dcc.Dropdown(id='db-wing-put-dropdown', options=WING_OPTIONS, value=2, clearable=False)], width=4),
                dbc.Col([dbc.Label('Call-Flügel Breite (Strikes):', html_for='db-wing-call-dropdown', width='auto'),
                         dcc.Dropdown(id='db-wing-call-dropdown', options=WING_OPTIONS, value=2, clearable=False)], width=4),
            ], className='mt-3'),
            html.P('Struktur: Put-Butterfly (Zentrum unter Spot) + Call-Butterfly (Zentrum ueber Spot). '
                   'Gewinn-Zelt zwischen den beiden Butterfly-Zentren.', className='text-muted small'),
            dbc.Row([
                dbc.Col([dbc.Label('Optionen zum Eröffnen (Anzahl):', html_for='db-open'),
                         dcc.Input(id='db-open', type='number', value=8, min=0, step=1, style={'width': '100%'})], width=2),
                dbc.Col([dbc.Label('Optionen zum Schließen (Anzahl):', html_for='db-close'),
                         dcc.Input(id='db-close', type='number', value=8, min=0, step=1, style={'width': '100%'})], width=2),
                dbc.Col([dbc.Label('Kosten je Option-Transaktion ($):', html_for='db-fee'),
                         dcc.Input(id='db-fee', type='number', value=0.65, min=0, step=0.01, style={'width': '100%'})], width=3),
                dbc.Col([dbc.Checkbox(id='db-fee-toggle', label='Transaktionskosten berücksichtigen', value=True)],
                        width=4),
            ], className='mt-2 mb-2 align-items-end'),
            dbc.Row([
                dbc.Col([dcc.Graph(id='chart-double')], width=12),
            ], className='mt-3'),
            dbc.Row([
                dbc.Col([dash_table.DataTable(
                    id='table-double',
                    columns=[
                        {'name': 'Put K Low', 'id': 'put_k_low'},
                        {'name': 'Put K Mid', 'id': 'put_k_mid'},
                        {'name': 'Put K High', 'id': 'put_k_high'},
                        {'name': 'Call K Low', 'id': 'call_k_low'},
                        {'name': 'Call K Mid', 'id': 'call_k_mid'},
                        {'name': 'Call K High', 'id': 'call_k_high'},
                        {'name': 'Debit', 'id': 'debit'},
                        {'name': 'Max Profit', 'id': 'max_profit'},
                        {'name': 'Max Loss', 'id': 'max_loss'},
                        {'name': 'BE Low', 'id': 'be_low'},
                        {'name': 'BE High', 'id': 'be_high'},
                        {'name': 'R/R', 'id': 'rr'},
                    ],
                    data=[], page_size=15, sort_action='native',
                    style_table={'overflowX': 'auto'},
                    style_cell={'textAlign': 'left', 'padding': '5px'},
                    style_header={'fontWeight': 'bold'})], width=12),
            ], className='mt-3'),
            dbc.Row([
                dbc.Col([html.H5('Gefundene Optionen (beste Strategie)', className='mt-3'),
                         dash_table.DataTable(
                             id='table-double-legs',
                             columns=[{'name': 'Leg', 'id': 'leg'}] + chain_table_columns(),
                             data=[], page_size=12,
                             style_table={'overflowX': 'auto'},
                             style_cell={'textAlign': 'center', 'padding': '5px'},
                             style_header={'fontWeight': 'bold'})], width=12),
            ], className='mt-2'),
        ]),
    ], className='mb-4'),

    # Footer
    dbc.Row([
        dbc.Col([
            html.Hr(),
            html.P('Daten via yfinance (finance.yahoo.com, inoffiziell). Delta/Gamma eigens berechnet '
                   '(Black-Scholes, r aus Yahoo-Info bzw. 4% Fallback). Keine Anlageberatung.',
                   className='text-muted small text-center'),
        ], width=12),
    ]),
], fluid=True)

# ----------------- Callbacks -----------------
@app.callback(
    Output('kpi-cards', 'children'),
    Output('dropdown-expiration', 'options'),
    Output('dropdown-expiration', 'value'),
    Output('bw-expiration-dropdown', 'options'),
    Output('bw-expiration-dropdown', 'value'),
    Output('db-expiration-dropdown', 'options'),
    Output('db-expiration-dropdown', 'value'),
    Input('ticker-input', 'value'),
    Input('btn-refresh', 'n_clicks'),
    State('ticker-input', 'value'),
    prevent_initial_call=True,
)
def load_ticker_data(ticker, n_clicks, state_ticker):
    """Zentrale Datenladung: komplette Kette holen, KPIs + Expiry-Dropdowns setzen."""
    ticker = state_ticker or ticker
    if not ticker:
        return [], [], None, [], None
    try:
        _chain_cache.pop(ticker, None)  # Refresh erzwingen
        contracts = fetch_option_chain_with_greeks(ticker)
        meta = get_meta(ticker)
        exp_opts = [{'label': e, 'value': e} for e in meta['expiries']]
        first_exp = meta['expiries'][0] if meta['expiries'] else None
        cards = [
            ('Kurs', f"${meta['spot']:.2f}" if meta['spot'] else 'N/A', 'primary'),
            ('Kontrakte (Kette)', f"{len(contracts):,}", 'info'),
            ('Ablaufdaten', f"{len(meta['expiries'])}", 'secondary'),
            ('Stand', datetime.now().strftime('%d.%m.%Y %H:%M'), 'success'),
        ]
        kpis = dbc.Row([
            dbc.Col(dbc.Card([dbc.CardBody([
                html.H6(t, className='card-title text-muted small mb-1'),
                html.H4(v, className='card-text mb-0'),
            ])], color=c, outline=True, className='h-100'), width=3, className='mb-2')
            for t, v, c in cards
        ])
        return kpis, exp_opts, first_exp, exp_opts, first_exp, exp_opts, first_exp
    except Exception:
        return [], [], None, [], None, [], None

@app.callback(
    Output('table-chain', 'data'),
    Input('dropdown-expiration', 'value'),
    State('ticker-input', 'value'),
)
def update_tables(exp_date, ticker):
    if not ticker or not exp_date:
        return []
    contracts = fetch_option_chain_with_greeks(ticker)
    calls = [c for c in contracts if c['right'] == 'CALL' and c['expiry'] == exp_date]
    puts = [c for c in contracts if c['right'] == 'PUT' and c['expiry'] == exp_date]
    return fmt_combined_chain_rows(calls, puts)

@app.callback(
    Output('chart-chain', 'figure'),
    Input('dropdown-expiration', 'value'),
    Input('radio-call-put', 'value'),
    State('ticker-input', 'value'),
)
def update_chain_chart(exp_date, right, ticker):
    fig = go.Figure()
    fig.update_layout(title='Keine Daten', template='plotly_white', height=420)
    if not ticker or not exp_date:
        return fig
    contracts = fetch_option_chain_with_greeks(ticker)
    sel = [c for c in contracts if c['right'] == right and c['expiry'] == exp_date]
    if not sel:
        fig.update_layout(title=f'Keine {right}s fuer {exp_date}')
        return fig
    sel.sort(key=lambda c: c['strike'])
    strikes = [c['strike'] for c in sel]
    mids = [c['mid'] for c in sel]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=strikes, y=mids, mode='lines+markers', name='Mid Preis',
                             line=dict(color='blue', width=2)))
    fig.add_trace(go.Scatter(x=strikes, y=[c['iv'] * 100 for c in sel], mode='lines+markers',
                             name='IV %', yaxis='y2', line=dict(color='orange', width=1, dash='dot')))
    meta = get_meta(ticker)
    if meta['spot']:
        fig.add_vline(x=meta['spot'], line_dash='dash', line_color='grey', annotation_text='Spot')
    fig.update_layout(title=f'{ticker} {right}s {exp_date}: Preis & IV vs Strike',
                      template='plotly_white', height=420,
                      yaxis=dict(title='Mid Preis'),
                      yaxis2=dict(title='IV %', overlaying='y', side='right'),
                      xaxis_title='Strike')
    return fig

@app.callback(
    Output('chart-greeks', 'figure'),
    Input('dropdown-expiration', 'value'),
    Input('radio-call-put', 'value'),
    State('ticker-input', 'value'),
)
def update_greeks_chart(exp_date, right, ticker):
    fig = go.Figure()
    fig.update_layout(title='Keine Daten', template='plotly_white', height=420)
    if not ticker or not exp_date:
        return fig
    contracts = fetch_option_chain_with_greeks(ticker)
    sel = [c for c in contracts if c['right'] == right and c['expiry'] == exp_date and c['delta'] is not None]
    if not sel:
        fig.update_layout(title=f'Keine {right}s mit Delta-Daten fuer {exp_date}')
        return fig
    sel.sort(key=lambda c: c['strike'])
    strikes = [c['strike'] for c in sel]
    deltas = [c['delta'] for c in sel]
    gammas = [c['gamma'] for c in sel]
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=strikes, y=deltas, mode='lines+markers', name='Delta',
                             line=dict(color='green', width=2)))
    fig.add_trace(go.Scatter(x=strikes, y=gammas, mode='lines+markers', name='Gamma',
                             yaxis='y2', line=dict(color='red', width=2)))
    meta = get_meta(ticker)
    if meta['spot']:
        fig.add_vline(x=meta['spot'], line_dash='dash', line_color='grey', annotation_text='Spot')
    fig.update_layout(title=f'{ticker} {right}s {exp_date}: Delta & Gamma vs Strike (berechnet)',
                      template='plotly_white', height=420,
                      yaxis=dict(title='Delta'),
                      yaxis2=dict(title='Gamma', overlaying='y', side='right'),
                      xaxis_title='Strike')
    return fig

# ----------------- Broken Wing Butterfly Scan (Puts) -----------------
def scan_broken_butterflies(puts, wing_a, wing_b):
    """Scannt Put Broken Wing Butterflies: +1 Put K_high, -2 Puts K_mid, +1 Put K_low.
    K_mid = K_high - wing_a Strikes, K_low = K_mid - wing_b Strikes."""
    results = []
    if not puts:
        return results
    puts = sorted(puts, key=lambda c: c['strike'])
    n = len(puts)
    for i in range(n - wing_a - wing_b):
        c_high = puts[i + wing_a + wing_b]
        c_mid = puts[i + wing_b]
        c_low = puts[i]
        k_high, k_mid, k_low = c_high['strike'], c_mid['strike'], c_low['strike']
        debit = c_high['mid'] + c_low['mid'] - 2 * c_mid['mid']
        # Payoff numerisch ueber S-Gitter
        s_lo = k_low * 0.7
        s_hi = k_high * 1.3
        s_grid = np.linspace(s_lo, s_hi, 400)
        payoff = (np.maximum(k_high - s_grid, 0) - 2 * np.maximum(k_mid - s_grid, 0)
                  + np.maximum(k_low - s_grid, 0) - debit)
        max_profit = float(payoff.max())
        max_loss = float(payoff.min())
        # Breakevens: Vorzeichenwechsel
        bes = []
        for j in range(len(s_grid) - 1):
            if payoff[j] == 0:
                bes.append(float(s_grid[j]))
            elif payoff[j] * payoff[j + 1] < 0:
                # lineare Interpolation
                be = s_grid[j] + (0 - payoff[j]) * (s_grid[j + 1] - s_grid[j]) / (payoff[j + 1] - payoff[j])
                bes.append(float(be))
        rr = max_profit / abs(max_loss) if max_loss < 0 else (999 if max_profit > 0 else 0)
        results.append({
            'k_low': k_low, 'k_mid': k_mid, 'k_high': k_high,
            'wing_up': k_high - k_mid, 'wing_low': k_mid - k_low,
            'debit': round(debit, 2),
            'max_profit': round(max_profit, 2),
            'max_loss': round(max_loss, 2),
            'be_low': round(bes[0], 2) if bes else None,
            'be_high': round(bes[-1], 2) if len(bes) > 1 else None,
            'rr': round(rr, 2),
            '_payoff_s': s_grid, '_payoff': payoff,
        })
    return results


def scan_double_butterflies(puts, calls, spot, wing_p, wing_c):
    """Scannt Double Butterflies: Put-Butterfly (Zentrum unter Spot) + Call-Butterfly (Zentrum ueber Spot).
    Beide mit gleichen Fluegelbreiten in Strike-Schritten (wing_p / wing_c).
    """
    results = []
    if not puts or not calls or not spot:
        return results
    puts = sorted(puts, key=lambda c: c['strike'])
    calls = sorted(calls, key=lambda c: c['strike'])
    for ip in range(len(puts)):
        p_mid = puts[ip]
        if p_mid['strike'] >= spot or ip - wing_p < 0 or ip + wing_p >= len(puts):
            continue
        p_low, p_mid_c, p_high = puts[ip - wing_p], puts[ip], puts[ip + wing_p]
        if not (p_low['strike'] < p_mid_c['strike'] < p_high['strike']):
            continue
        debit_p = p_low['mid'] + p_high['mid'] - 2 * p_mid_c['mid']
        for ic in range(len(calls)):
            c_mid = calls[ic]
            if c_mid['strike'] <= spot or ic - wing_c < 0 or ic + wing_c >= len(calls):
                continue
            c_low, c_mid_c, c_high = calls[ic - wing_c], calls[ic], calls[ic + wing_c]
            if not (c_low['strike'] < c_mid_c['strike'] < c_high['strike']):
                continue
            debit_c = c_low['mid'] + c_high['mid'] - 2 * c_mid_c['mid']
            debit = debit_p + debit_c
            s_lo = p_low['strike'] * 0.7
            s_hi = c_high['strike'] * 1.3
            s_grid = np.linspace(s_lo, s_hi, 600)
            payoff = (np.maximum(p_high['strike'] - s_grid, 0)
                      - 2 * np.maximum(p_mid_c['strike'] - s_grid, 0)
                      + np.maximum(p_low['strike'] - s_grid, 0)
                      + np.maximum(s_grid - c_low['strike'], 0)
                      - 2 * np.maximum(s_grid - c_mid_c['strike'], 0)
                      + np.maximum(s_grid - c_high['strike'], 0)
                      - debit)
            max_profit = float(payoff.max()); max_loss = float(payoff.min())
            bes = []
            for j in range(len(s_grid) - 1):
                if payoff[j] == 0:
                    bes.append(float(s_grid[j]))
                elif payoff[j] * payoff[j + 1] < 0:
                    bes.append(float(s_grid[j] + (0 - payoff[j]) * (s_grid[j + 1] - s_grid[j]) / (payoff[j + 1] - payoff[j])))
            rr = max_profit / abs(max_loss) if max_loss < 0 else (999 if max_profit > 0 else 0)
            results.append({
                'kp_low': p_low['strike'], 'kp_mid': p_mid_c['strike'], 'kp_high': p_high['strike'],
                'kc_low': c_low['strike'], 'kc_mid': c_mid_c['strike'], 'kc_high': c_high['strike'],
                'debit': round(debit, 2), 'max_profit': round(max_profit, 2), 'max_loss': round(max_loss, 2),
                'be_low': round(bes[0], 2) if bes else None,
                'be_high': round(bes[-1], 2) if len(bes) > 1 else None,
                'rr': round(rr, 2), '_s': s_grid, '_payoff': payoff,
            })
    return results


@app.callback(
    Output('chart-butterfly', 'figure'),
    Output('table-butterfly', 'data'),
    Output('table-butterfly-legs', 'data'),
    Input('bw-expiration-dropdown', 'value'),
    Input('bw-wing-a-dropdown', 'value'),
    Input('bw-wing-b-dropdown', 'value'),
    Input('bw-open', 'value'),
    Input('bw-close', 'value'),
    Input('bw-fee', 'value'),
    Input('bw-fee-toggle', 'value'),
    State('ticker-input', 'value'),
)
def update_butterfly(exp_date, wing_a, wing_b, n_open, n_close, fee, fee_on, ticker):
    empty_fig = go.Figure()
    empty_fig.update_layout(title='Keine Daten', template='plotly_white', height=420)
    if not ticker or not exp_date or not wing_a or not wing_b:
        return empty_fig, [], []
    try:
        contracts = fetch_option_chain_with_greeks(ticker)
        puts = [c for c in contracts if c['right'] == 'PUT' and c['expiry'] == exp_date]
        results = scan_broken_butterflies(puts, wing_a, wing_b)
        if not results:
            empty_fig.update_layout(title=f'Keine Puts fuer {exp_date}')
            return empty_fig, [], []
        # Tabellendaten: beste Kandidaten nach R/R
        table = sorted(results, key=lambda r: r['rr'], reverse=True)[:40]
        table_rows = [{
            'k_low': f"{r['k_low']:.2f}", 'k_mid': f"{r['k_mid']:.2f}", 'k_high': f"{r['k_high']:.2f}",
            'wing_up': f"{r['wing_up']:.2f}", 'wing_low': f"{r['wing_low']:.2f}",
            'debit': f"{r['debit']:.2f}", 'max_profit': f"{r['max_profit']:.2f}",
            'max_loss': f"{r['max_loss']:.2f}",
            'be_low': f"{r['be_low']:.2f}" if r['be_low'] is not None else '-',
            'be_high': f"{r['be_high']:.2f}" if r['be_high'] is not None else '-',
            'rr': f"{r['rr']:.2f}",
        } for r in table]
        # Payoff-Chart des besten Kandidaten
        best = table[0]
        total_fee = float(((n_open or 0) + (n_close or 0)) * (fee or 0)) if fee_on else 0.0
        fee_share = total_fee / 100.0
        payoff_adj = best['_payoff'] - fee_share
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=best['_payoff_s'], y=payoff_adj, mode='lines',
                                 name='Payoff bei Expiry', line=dict(color='blue', width=2),
                                 fill='tozeroy'))
        meta = get_meta(ticker)
        for k, lbl, col in ((best['k_low'], 'K Low', 'green'), (best['k_mid'], 'K Mid', 'orange'),
                            (best['k_high'], 'K High', 'red')):
            fig.add_vline(x=k, line_dash='dot', line_color=col, annotation_text=lbl)
        if meta['spot']:
            fig.add_vline(x=meta['spot'], line_dash='dash', line_color='grey', annotation_text='Spot')
        fig.add_hline(y=0, line_color='black', line_width=1)

        # --- Butterfly-Kennzahlen (Net, Max Profit/Loss, Breakevens, Chance of Profit) ---
        T = (datetime.strptime(exp_date, '%Y-%m-%d') - datetime.now()).total_seconds() / (365.0 * 24 * 3600)
        r_free = meta.get('r', R_FREE)
        spot = meta['spot']
        # ATM-IV aus dem Put nahe am Spot
        if puts:
            atm = min(puts, key=lambda c: abs(c['strike'] - (spot or 0)))
            sigma_atm = float(atm['iv']) if atm['iv'] is not None else 0.30
        else:
            sigma_atm = 0.30
        k_low = best['k_low']; k_mid = best['k_mid']; k_high = best['k_high']
        debit = best['debit']
        max_profit = float(payoff_adj.max()); max_loss = float(payoff_adj.min())
        # Breakevens der adjustierten Kurve
        many = []
        for j in range(len(payoff_adj) - 1):
            if payoff_adj[j] * payoff_adj[j + 1] < 0:
                many.append(float(best['_payoff_s'][j] + (0 - payoff_adj[j]) * (best['_payoff_s'][j + 1] - best['_payoff_s'][j]) / (payoff_adj[j + 1] - payoff_adj[j])))
        be_low = many[0] if many else None
        be_high = many[-1] if len(many) > 1 else None
        rr = max_profit / abs(max_loss) if max_loss < 0 else (999 if max_profit > 0 else 0)
        prob = 0.0
        if spot is not None and T > 0 and sigma_atm > 0:
            s_grid = np.linspace(k_low * 0.3, k_high * 2.5, 1000)
            mu = np.log(spot) + (r_free - 0.5 * sigma_atm ** 2) * T
            sd = sigma_atm * np.sqrt(T)
            dz = (np.log(s_grid) - mu) / sd
            dens = np.exp(-0.5 * dz ** 2) / (s_grid * sd * np.sqrt(2 * np.pi))
            ds = s_grid[1] - s_grid[0]
            payoff_wide = (np.maximum(k_high - s_grid, 0) - 2 * np.maximum(k_mid - s_grid, 0)
                           + np.maximum(k_low - s_grid, 0) - debit - fee_share)
            prob = float(np.sum(dens[payoff_wide > 0]) * ds) if ds > 0 else 0.0
        ann_text = (
            f"Net Debit/Credit: {debit:+.2f}<br>"
            f"Max Profit: {max_profit:.2f}<br>"
            f"Max Loss: {max_loss:.2f}<br>"
            f"Breakeven: {f'{be_low:.2f}' if be_low is not None else '-'} / {f'{be_high:.2f}' if be_high is not None else '-'}<br>"
            f"Chance of Profit: {prob * 100:.1f}%<br>"
            f"Transaktionskosten: {total_fee:.2f} $ ({int((n_open or 0)+(n_close or 0))} × {fee or 0:.2f})"
        )
        fig.add_annotation(text=ann_text, xref='paper', yref='paper', x=0.02, y=0.98,
                           showarrow=False, bgcolor='rgba(255,255,255,0.85)', font_size=11)
        if be_low is not None:
            fig.add_vline(x=be_low, line_dash='dot', line_color='orange', annotation_text=f'BE {be_low:.2f}')
        if be_high is not None:
            fig.add_vline(x=be_high, line_dash='dot', line_color='orange', annotation_text=f'BE {be_high:.2f}')

        fig.update_layout(
            title=(f'{ticker} Put Broken Wing Butterfly {exp_date} | '
                   f"K {best['k_low']:.0f}/{best['k_mid']:.0f}/{best['k_high']:.0f} | "
                   f"Debit {best['debit']:.2f} | MaxProf {best['max_profit']:.2f} | R/R {best['rr']:.2f}"),
            xaxis_title='Underlying bei Expiry', yaxis_title='P/L',
            template='plotly_white', height=450)
        legs_rows = legs_chain_rows(contracts, exp_date, [
            (best['k_low'], '+1 Put'), (best['k_mid'], '-2 Puts'), (best['k_high'], '+1 Put')])
        return fig, table_rows, legs_rows
    except Exception:
        return empty_fig, [], []



@app.callback(
    Output('chart-double', 'figure'),
    Output('table-double', 'data'),
    Output('table-double-legs', 'data'),
    Input('db-expiration-dropdown', 'value'),
    Input('db-wing-put-dropdown', 'value'),
    Input('db-wing-call-dropdown', 'value'),
    Input('db-open', 'value'),
    Input('db-close', 'value'),
    Input('db-fee', 'value'),
    Input('db-fee-toggle', 'value'),
    State('ticker-input', 'value'),
)
def update_double(exp_date, wing_p, wing_c, n_open, n_close, fee, fee_on, ticker):
    empty_fig = go.Figure()
    empty_fig.update_layout(title='Keine Daten', template='plotly_white', height=450)
    if not ticker or not exp_date or not wing_p or not wing_c:
        return empty_fig, [], []
    try:
        contracts = fetch_option_chain_with_greeks(ticker)
        meta = get_meta(ticker)
        spot = meta['spot']
        puts = [c for c in contracts if c['right'] == 'PUT' and c['expiry'] == exp_date]
        calls = [c for c in contracts if c['right'] == 'CALL' and c['expiry'] == exp_date]
        results = scan_double_butterflies(puts, calls, spot, wing_p, wing_c)
        if not results:
            empty_fig.update_layout(title=f'Keine Double Butterfly fuer {exp_date}')
            return empty_fig, [], []
        table = sorted(results, key=lambda r: r['max_profit'], reverse=True)[:40]
        table_rows = [{
            'put_k_low': f"{r['kp_low']:.2f}", 'put_k_mid': f"{r['kp_mid']:.2f}",
            'put_k_high': f"{r['kp_high']:.2f}", 'call_k_low': f"{r['kc_low']:.2f}",
            'call_k_mid': f"{r['kc_mid']:.2f}", 'call_k_high': f"{r['kc_high']:.2f}",
            'debit': f"{r['debit']:.2f}", 'max_profit': f"{r['max_profit']:.2f}",
            'max_loss': f"{r['max_loss']:.2f}", 'be_low': f"{r['be_low']:.2f}" if r['be_low'] is not None else '-',
            'be_high': f"{r['be_high']:.2f}" if r['be_high'] is not None else '-', 'rr': f"{r['rr']:.2f}",
        } for r in table]
        best = table[0]
        total_fee = float(((n_open or 0) + (n_close or 0)) * (fee or 0)) if fee_on else 0.0
        fee_share = total_fee / 100.0
        payoff_adj = best['_payoff'] - fee_share
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=best['_s'], y=payoff_adj, mode='lines',
                                 name='Payoff bei Expiry', line=dict(color='blue', width=2),
                                 fill='tozeroy'))
        for k, lbl, col in ((best['kp_low'], 'Kp Low', 'green'), (best['kp_mid'], 'Kp Mid', 'orange'),
                            (best['kp_high'], 'Kp High', 'red'), (best['kc_low'], 'Kc Low', 'green'),
                            (best['kc_mid'], 'Kc Mid', 'orange'), (best['kc_high'], 'Kc High', 'red')):
            fig.add_vline(x=k, line_dash='dot', line_color=col, annotation_text=lbl)
        if spot:
            fig.add_vline(x=spot, line_dash='dash', line_color='grey', annotation_text='Spot')
        fig.add_hline(y=0, line_color='black', line_width=1)
        T = (datetime.strptime(exp_date, '%Y-%m-%d') - datetime.now()).total_seconds() / (365.0 * 24 * 3600)
        r_free = meta.get('r', R_FREE)
        all_exp = puts + calls
        atm = min(all_exp, key=lambda c: abs(c['strike'] - (spot or 0)))
        sigma_atm = float(atm['iv']) if atm['iv'] is not None else 0.30
        if spot and T > 0 and sigma_atm > 0:
            s_grid = np.linspace(best['kp_low'] * 0.3, best['kc_high'] * 2.5, 1000)
            mu = np.log(spot) + (r_free - 0.5 * sigma_atm ** 2) * T
            sd = sigma_atm * np.sqrt(T)
            dz = (np.log(s_grid) - mu) / sd
            dens = np.exp(-0.5 * dz ** 2) / (s_grid * sd * np.sqrt(2 * np.pi))
            ds = s_grid[1] - s_grid[0]
            payoff_wide = (np.maximum(best['kp_high'] - s_grid, 0) - 2 * np.maximum(best['kp_mid'] - s_grid, 0)
                           + np.maximum(best['kp_low'] - s_grid, 0) - best['debit']
                           + np.maximum(s_grid - best['kc_low'], 0) - 2 * np.maximum(s_grid - best['kc_mid'], 0)
                           + np.maximum(s_grid - best['kc_high'], 0) - best['debit'] - fee_share)
            prob = float(np.sum(dens[payoff_wide > 0]) * ds) if ds > 0 else 0.0
        many = []
        for j in range(len(payoff_adj) - 1):
            if payoff_adj[j] * payoff_adj[j + 1] < 0:
                many.append(float(best['_s'][j] + (0 - payoff_adj[j]) * (best['_s'][j + 1] - best['_s'][j]) / (payoff_adj[j + 1] - payoff_adj[j])))
        be_low_adj = many[0] if many else None
        be_high_adj = many[-1] if len(many) > 1 else None
        ann_text = (
            f"Net Debit/Credit: {best['debit']:+.2f}<br>"
            f"Max Profit: {float(payoff_adj.max()):.2f}<br>"
            f"Max Loss: {float(payoff_adj.min()):.2f}<br>"
            f"Breakeven: {f'{be_low_adj:.2f}' if be_low_adj is not None else '-'} / "
            f"{f'{be_high_adj:.2f}' if be_high_adj is not None else '-'}.<br>"
            f"Chance of Profit: {prob * 100:.1f}%<br>"
            f"Transaktionskosten: {total_fee:.2f} $ ({int((n_open or 0)+(n_close or 0))} × {fee or 0:.2f})"
        )
        fig.add_annotation(text=ann_text, xref='paper', yref='paper', x=0.02, y=0.98,
                           showarrow=False, bgcolor='rgba(255,255,255,0.85)', font_size=11)
        if best['be_low'] is not None:
            fig.add_vline(x=best['be_low'], line_dash='dot', line_color='orange', annotation_text=f'BE {best["be_low"]}')
        if best['be_high'] is not None:
            fig.add_vline(x=best['be_high'], line_dash='dot', line_color='orange', annotation_text=f'BE {best["be_high"]}')
        fig.update_layout(
            title=(f'{ticker} Double Butterfly {exp_date} | '
                   f"Put-Fly Kp {best['kp_low']:.0f}/{best['kp_mid']:.0f}/{best['kp_high']:.0f} | "
                   f"Call-Fly Kc {best['kc_low']:.0f}/{best['kc_mid']:.0f}/{best['kc_high']:.0f} | "
                   f"Debit {best['debit']:.2f} | MaxProf {best['max_profit']:.2f} | R/R {best['rr']:.2f}"),
            xaxis_title='Underlying bei Expiry', yaxis_title='P/L',
            template='plotly_white', height=450)
        legs_rows = legs_chain_rows(contracts, exp_date, [
            (best['kp_low'], '+1 Put'), (best['kp_mid'], '-2 Puts'), (best['kp_high'], '+1 Put'),
            (best['kc_low'], '+1 Call'), (best['kc_mid'], '-2 Calls'), (best['kc_high'], '+1 Call')])
        return fig, table_rows, legs_rows
    except Exception:
        return empty_fig, [], []


@app.callback(
    Output('spot-display', 'children'),
    Input('ticker-input', 'value'),
)
def update_spot_display(ticker):
    if not ticker:
        return 'Aktie: -'
    try:
        meta = get_meta(ticker)
        spot = meta['spot']
        return f'Aktie: {spot:.2f}' if spot is not None else 'Aktie: -'
    except Exception:
        return 'Aktie: -'

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=8053, debug=False)
