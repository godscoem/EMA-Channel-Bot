# -*- coding: utf-8 -*-
import os
import warnings
warnings.filterwarnings("ignore", category=RuntimeWarning, message="invalid value encountered in scalar divide")
import asyncio
import logging
import pandas as pd
import numpy as np
from dotenv import load_dotenv
from telegram import Bot
import pandas_ta as ta
import threading
import dash
from dash import dcc, html, dash_table
from dash.dependencies import Input, Output
import ccxt.async_support as ccxt
import time
import gspread
from google.oauth2.service_account import Credentials
import time_utils as tu
import datetime
import google.generativeai as genai
from gnews import GNews
class AIAssistant:
    def __init__(self, api_key):
        try:
            genai.configure(api_key=api_key)
            self.model = genai.GenerativeModel('gemini-1.5-flash')
            self.google_news = GNews(language='en', country='US', period='1d')
            logging.info("✅ Gemini AI 어시스턴트가 성공적으로 초기화되었습니다.")
        except Exception as e:
            logging.error(f"🚨 Gemini AI 어시스턴트 초기화 실패: {e}")
            self.model = None

    async def get_market_briefing(self, symbols: list):
        """추적 중인 자산에 대한 최신 뉴스를 기반으로 시장 브리핑을 생성합니다."""
        if not self.model: return "AI 모델이 초기화되지 않았습니다."
        
        all_news_text = ""
        for symbol in symbols:
            coin_name = symbol.split('/')[0] # 'TIA/USDC' -> 'TIA'
            try:
                news = self.google_news.get_news(f'{coin_name} crypto')
                if news:
                    all_news_text += f"\n--- {coin_name} 최신 뉴스 헤드라인 ---\n"
                    for i, article in enumerate(news[:3]): # 자산별 뉴스 3개만 사용
                        all_news_text += f"- {article['title']}\n"
            except Exception as e:
                logging.warning(f"[{symbol}] 뉴스 검색 중 오류 발생: {e}")
                
        if not all_news_text:
            return "최신 뉴스를 가져올 수 없어 시장 브리핑을 생성할 수 없습니다."

        prompt = f"""
        You are a top-tier crypto market analyst at a Wall Street hedge fund.
        Based on the following recent news headlines, provide a concise, expert-level market analysis and sentiment briefing for the tracked assets.
        Search around short-term news and issues for day traders who need to respond quickly to real-time news.
        Structure your response in Korean with the following format:

        **[헤드라인 기반 AI 시장 브리핑]**

        **📈 종합 센티먼트:** (금일과 전일 시장 분위기를 '긍정적', '부정적', '중립적' 등으로 요약)

        **🔍 자산별 분석:**
        - **[자산명 1]:** (해당 자산 관련 헤드라인을 바탕으로 한 센티먼트 및 주요 동향 분석)
        - **[자산명 2]:** (분석 내용)
        - ...

        **⚠️ 주요 리스크 및 기회:** (헤드라인에서 발견된 잠재적 리스크나 기회 요인)

        **📈 금일 및 금주 이벤트** (금일 금주 겸제, 금융 분야의 이벤트나 행사, 발표 등이 있다면 날짜와 시간, 결과 예측 등을 종합하여 요약)

        ---
        {all_news_text}
        ---
        """
        try:
            response = await self.model.generate_content_async(prompt)
            return response.text
        except Exception as e:
            logging.error(f"AI 시장 브리핑 생성 실패: {e}")
            return "AI 시장 브리핑 생성 중 오류가 발생했습니다."

    async def get_trade_review(self, trade_log: dict):
        """종료된 거래에 대한 AI 거래 복기 리포트를 생성합니다."""
        if not self.model: return "AI 모델이 초기화되지 않았습니다."

        prompt = f"""
        You are a world-class trading coach and quant analyst.
        Analyze the following completed trade log and provide sharp, insightful feedback in Korean.
        Focus on the good points and areas for improvement. Structure the response format as follows:

        **[AI 거래 복기]**

        **📊 거래 요약:**
        - **종목:** {trade_log.get('Symbol', 'N/A')}
        - **포지션:** {trade_log.get('Position Direction', 'N/A')}
        - **진입 근거:** {trade_log.get('Entry Rationale', 'N/A')}
        - **청산 사유:** {trade_log.get('Close Reason', 'N/A')}
        - **실현 손익:** ${trade_log.get('Realized PnL', 0):.2f}

        **👍 잘한 점 (Good Points):**
        - (거래에서 긍정적으로 평가할 만한 부분을 1-2가지 분석)

        **🤔 개선할 점 (Areas for Improvement):**
        - (데이터에 기반하여 거래를 더 개선할 수 있는 부분을 1-2가지 날카롭게 지적)

        **💡 종합 의견:**
        - (이번 거래에 대한 최종적인 평가 및 조언)
        """
        try:
            response = await self.model.generate_content_async(prompt)
            return response.text
        except Exception as e:
            logging.error(f"AI 거래 복기 생성 실패: {e}")
            return "AI 거래 복기 생성 중 오류가 발생했습니다."


# --- 구글 시트 로거 클래스 ---
class GoogleSheetLogger:
    def __init__(self, credentials_path, sheet_key):
        try:
            scope = ['https://spreadsheets.google.com/feeds', 'https://www.googleapis.com/auth/drive']
            creds = Credentials.from_service_account_file(credentials_path, scopes=scope)
            self.client = gspread.authorize(creds)
            self.sheet = self.client.open_by_key(sheet_key).sheet1
            logging.info("Google Sheets와 성공적으로 연결되었습니다.")
        except Exception as e:
            logging.error(f"Google Sheets 연결 실패: {e}")
            self.client = None
            self.sheet = None

    async def log_trade(self, trade_data):
        if not self.client or not self.sheet:
            logging.warning("Google Sheets에 연결되지 않아 거래 기록을 건너뜁니다.")
            return
        try:
            # 시트가 비어있으면 헤더(첫 줄) 추가
            if not self.sheet.get('A1'):
                headers = list(trade_data.keys())
                self.sheet.append_row(headers)
            
            row_to_append = list(trade_data.values())
            self.sheet.append_row(row_to_append)
            logging.info(f"[{trade_data['Symbol']}] 거래 기록을 Google Sheets에 저장했습니다.")
        except Exception as e:
            logging.error(f"Google Sheets에 거래 기록 저장 실패: {e}")

# --- .env 파일에서 환경 변수 로드 ---
load_dotenv()

# --- 로그 설정 ---
logging.getLogger('werkzeug').setLevel(logging.ERROR)
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('ema_channel_strategy.log'),
        logging.StreamHandler()
    ]
)

# --- 텔레그램 알림 클래스 ---
class TelegramNotifier:
    def __init__(self, token, chat_id):
        self.bot = Bot(token=token)
        self.chat_id = chat_id

    async def send_message(self, text):
        try:
            await self.bot.send_message(chat_id=self.chat_id, text=text)
        except Exception as e:
            logging.error(f"텔레그램 메시지 발송 실패: {e}")

# --- 공유 자산 관리를 위한 클래스 ---
class SharedEquity:
    def __init__(self, initial_capital):
        self._equity = initial_capital
        self._lock = asyncio.Lock()

    async def update(self, pnl):
        async with self._lock:
            self._equity += pnl
    
    def get(self):
        return self._equity
    
    async def refresh_from_exchange(self, exchange):
        try:
            balance = await exchange.fetch_balance()
            total_equity = balance.get('total', {}).get('USDC', self._equity)
            async with self._lock:
                self._equity = total_equity
        except Exception as e:
            logging.error(f"실시간 자산 정보 업데이트 실패: {e}")


# --- 실시간 대시보드 클래스 ---
class LiveDashboard:
    def __init__(self, strategy_instances, shared_equity, exchange):
        self.strategy_instances = strategy_instances
        self.shared_equity = shared_equity
        self.exchange = exchange
        self.app = dash.Dash(__name__)
        self.app.layout = html.Div(style={'backgroundColor': '#111111', 'color': '#FFFFFF'}, children=[
            dcc.Interval(id='interval-component', interval=5*1000, n_intervals=0),
            html.H1("Multi-Asset Quant System Dashboard"),
            html.H3(id='total-equity-output'),
            html.Hr(),
            html.H4("Asset Status"),
            dash_table.DataTable(
                id='asset-status-table',
                columns=[
                    {'name': col, 'id': col} for col in ['Symbol', 'Status', 'Entry Price', 'Position Size (USD)', 'Unrealized PnL']
                ],
                style_cell={'textAlign': 'left', 'backgroundColor': 'rgb(50, 50, 50)', 'color': 'white'},
                style_header={'backgroundColor': 'rgb(30, 30, 30)','color': 'white', 'fontWeight': 'bold'},
            )
        ])
        self._register_callbacks()

    def _register_callbacks(self):
        @self.app.callback(
            [Output('asset-status-table', 'data'), Output('total-equity-output', 'children')],
            Input('interval-component', 'n_intervals')
        )
        async def update_dashboard(n):
            await self.shared_equity.refresh_from_exchange(self.exchange)
            tasks = [s.get_live_dashboard_data() for s in self.strategy_instances]
            table_data = await asyncio.gather(*tasks)
            equity_text = f"Total Real-Time Equity: ${self.shared_equity.get():,.2f}"
            return table_data, equity_text

    def run(self):
        thread = threading.Thread(target=self.app.run, kwargs={'port': 8050, 'debug': False})
        thread.daemon = True
        thread.start()

# --- 핵심 전략 클래스 ---
class EmaChannelStrategy:
    # ✅ 괄호 안 파라미터 목록의 맨 뒤에 ai_assistant를 추가합니다.
    def __init__(self, exchange, symbol, timeframe, params, notifier, google_logger, shared_equity, ai_assistant):
        self.exchange = exchange
        self.symbol = symbol
        self.timeframe = timeframe
        self.params = params
        self.notifier = notifier
        self.google_logger = google_logger
        self.shared_equity = shared_equity
        self.ai_assistant = ai_assistant # ✅ 이제 파라미터로 전달받았으므로 정상적으로 작동합니다.
        self.df = pd.DataFrame()

        # 포지션 상태 변수
        self.in_position = False
        self.position_side = None
        self.entry_price = 0.0
        self.position_size = 0.0
        self.position_size_usd = 0.0
        self.entry_time = None
        self.entry_reason = ""
        
        # 분할 익절 상태 변수
        self.entry_atr = 0.0
        self.sl_price = 0.0
        self.tp1_price = 0.0
        self.tp2_price = 0.0
        self.tp1_taken = False
        self.tp1_order_id = None

    # [수정] 헬퍼 메서드를 '비동기'로 되돌리고, 내부의 await를 다시 사용
    async def _safe_fetch_ohlcv_async(self, symbol, timeframe, limit):
        max_retries = 5
        for attempt in range(max_retries):
            try:
                # fetch_ohlcv는 ccxt.async_support에서 '비동기' 메서드
                return await self.exchange.fetch_ohlcv(symbol, timeframe, limit=limit)
            except Exception as e:
                if attempt >= max_retries - 1:
                    logging.error(f"[{self.symbol}] 데이터 조회 최종 실패: {e}")
                    return None
                wait_time = 2**attempt
                logging.warning(f"[{self.symbol}] 데이터 조회 에러: {e}. {wait_time}초 후 재시도...")
                await asyncio.sleep(wait_time) # 비동기 대기
        return None

    # [수정] 초기 데이터 로드 역시 '비동기'로 되돌림
    async def fetch_initial_data(self):
        ohlcv = await self._safe_fetch_ohlcv_async(self.symbol, self.timeframe, limit=500)
        if ohlcv is None or len(ohlcv) == 0:
            raise RuntimeError(f"[{self.symbol}] 초기 데이터 로드에 실패했습니다.") 
        self.df = pd.DataFrame(ohlcv, columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
        self.df['timestamp'] = pd.to_datetime(self.df['timestamp'], unit='ms')
        self.df.set_index('timestamp', inplace=True)
        logging.info(f"[{self.symbol}] 초기 데이터 {len(self.df)}개 로드 완료")

    async def get_live_dashboard_data(self):
        try:
            position = await self._get_current_position()
            if not position:
                return {'Symbol': self.symbol, 'Status': '대기 중', 'Entry Price': '-', 'Position Size (USD)': '-', 'Unrealized PnL': '-'}
            
            ticker = await self.exchange.fetch_ticker(self.symbol)
            current_price = ticker['last']
            entry_price = float(position['entryPrice'])
            contracts = float(position['contracts'])
            notional_size = float(position['notional'])
            position_side = position['side']
            pnl = (current_price - entry_price) * contracts if position_side == 'long' else (entry_price - current_price) * contracts
            return {'Symbol': self.symbol, 'Status': position_side.upper(), 'Entry Price': f"${entry_price:,.4f}", 'Position Size (USD)': f"${notional_size:,.2f}", 'Unrealized PnL': f"${pnl:,.2f}"}
        except Exception as e:
            logging.error(f"[{self.symbol}] 대시보드 데이터 생성 실패: {e}")
            return {'Symbol': self.symbol, 'Status': '에러', 'Entry Price': '-', 'Position Size (USD)': '-', 'Unrealized PnL': '-'}

    def calculate_indicators(self):
        try:
            # ✅ [수정] 불필요하고 오류를 유발하는 전체 NaN 체크 로직을 제거합니다.
            #    (정확한 NaN 체크는 check_signals 내부에서 이미 수행 중입니다.)
            if np.any(self.df['close'] == 0): return False

            atr_col, cci_col = f'ATRr_{self.params["atr_period"]}', f'CCI_{self.params["cci_period"]}_0.015'
            self.df['ema_100'] = ta.ema(self.df['close'], length=self.params['ema_len'])
            self.df[atr_col] = ta.atr(self.df['high'], self.df['low'], self.df['close'], length=self.params['atr_period'])
            self.df[cci_col] = ta.cci(self.df['high'], self.df['low'], self.df['close'], length=self.params['cci_period'])
            self.df['upper_channel'] = self.df['ema_100'] + (self.df[atr_col] * self.params['atr_mult'])
            self.df['lower_channel'] = self.df['ema_100'] - (self.df[atr_col] * self.params['atr_mult'])
            self.df['ema_slope'] = self.df['ema_100'].diff(self.params['slope_len'])
            
            self.df['body_size'] = abs(self.df['close'] - self.df['open'])
            avg_body_size = ta.sma(self.df['body_size'], length=self.params['power_candle_lookback'])
            self.df['prev_avg_body_size'] = avg_body_size.shift(1)
            
            return True
        except Exception as e:
            logging.warning(f"[{self.symbol}] 지표 계산 중 오류: {e}.")
            return False

    async def check_signals(self, live_price: float, current_equity: float):
        if len(self.df) < self.params['ema_len'] + self.params['slope_len']: return
        latest, prev = self.df.iloc[-1], self.df.iloc[-2]
        cci_col = f'CCI_{self.params["cci_period"]}_0.015'
        atr_col = f'ATRr_{self.params["atr_period"]}'
        
        # ✅ [수정] NaN 값 체크에 Power Candle 지표 추가
        required_cols = ['upper_channel', 'lower_channel', 'ema_slope', cci_col, atr_col, 'prev_avg_body_size']
        if pd.isna(prev[required_cols]).any() or pd.isna(latest[required_cols]).any(): return

        # --- 포지션 보유 시 청산 로직 (기존과 동일) ---
        if self.in_position:
            current_atr = latest[atr_col]
            if self.position_side == 'long':
                potential_sl = live_price - (current_atr * self.params['sl_atr_mult'])
                floor_price = self.tp1_price if self.tp1_taken else self.sl_price
                new_sl_price = max(floor_price, potential_sl)
                if new_sl_price > self.sl_price: self.sl_price = new_sl_price
            elif self.position_side == 'short':
                potential_sl = live_price + (current_atr * self.params['sl_atr_mult'])
                floor_price = self.tp1_price if self.tp1_taken else self.sl_price
                new_sl_price = min(floor_price, potential_sl)
                if new_sl_price < self.sl_price: self.sl_price = new_sl_price
            
            close_reason = None
            if self.position_side == 'long':
                if live_price <= self.sl_price: close_reason = 'Trailing Stop Loss'
                elif not self.tp1_taken and live_price >= self.tp1_price: close_reason = 'TP1 Partial'
                elif self.tp1_taken and live_price >= self.tp2_price: close_reason = 'TP2 Final'
            elif self.position_side == 'short':
                if live_price >= self.sl_price: close_reason = 'Trailing Stop Loss'
                elif not self.tp1_taken and live_price <= self.tp1_price: close_reason = 'TP1 Partial'
                elif self.tp1_taken and live_price <= self.tp2_price: close_reason = 'TP2 Final'
            if close_reason:
                qty_to_close = self.position_size * (self.params['tp1_qty_pct'] / 100.0) if close_reason == 'TP1 Partial' else None
                await self.execute_trade('close', live_price, reason=close_reason, qty=qty_to_close)
        
        # --- 포지션 미보유 시 진입 로직 ---
        else:
            # 기존 진입 조건 계산
            is_trending = abs(latest[cci_col]) > self.params['cci_threshold']
            long_breakout = prev['close'] < prev['upper_channel'] and latest['close'] > latest['upper_channel']
            short_breakout = prev['close'] > prev['lower_channel'] and latest['close'] < latest['lower_channel']
            long_support = (prev['low'] > prev['lower_channel']) and (latest['low'] < latest['lower_channel'])
            short_resistance = (prev['high'] < prev['upper_channel']) and (latest['high'] > latest['upper_channel'])
            is_long_slope = latest['ema_slope'] > 0
            is_short_slope = latest['ema_slope'] < 0

            # ✅ [추가] Power Candle 조건 계산
            is_power_long_candle = (latest['close'] > latest['open']) and (latest['body_size'] > latest['prev_avg_body_size'] * self.params['power_candle_mult'])
            is_power_short_candle = (latest['close'] < latest['open']) and (latest['body_size'] > latest['prev_avg_body_size'] * self.params['power_candle_mult'])

            # 진단 로그 수정
            logging.info(f"[{self.symbol}] Signal Check | Trending: {is_trending}, Long Breakout: {long_breakout}, Long Support: {long_support}, Long Slope: {is_long_slope}, Power Candle: {is_power_long_candle}")
            logging.info(f"[{self.symbol}] Signal Check | Trending: {is_trending}, Short Breakout: {short_breakout}, Short Resistance: {short_resistance}, Short Slope: {is_short_slope}, Power Candle: {is_power_short_candle}")

            # ✅ [수정] 최종 진입 조건 조합에 Power Candle 필터 추가
            final_long_entry = (long_breakout or long_support) and is_long_slope and is_trending and is_power_long_candle
            final_short_entry = (short_breakout or short_resistance) and is_short_slope and is_trending and is_power_short_candle

            if final_long_entry:
                reason = "Breakout" if long_breakout else "Support"
                entry_rationale = f"Long {reason} Signal (Slope: {latest['ema_slope']:.2f}, CCI: {latest[cci_col]:.2f})"
                await self.execute_trade('long', latest['close'], reason=entry_rationale, equity_for_sizing=self.shared_equity.get())
                return f"✅ [{self.symbol}] 🟢 롱 포지션 진입 신호 발생!" # 진입 시도 시 메시지 반환
            elif final_short_entry:
                reason = "Breakout" if short_breakout else "Resistance"
                entry_rationale = f"Short {reason} Signal (Slope: {latest['ema_slope']:.2f}, CCI: {latest[cci_col]:.2f})"
                await self.execute_trade('short', latest['close'], reason=entry_rationale, equity_for_sizing=self.shared_equity.get())
                return f"✅ [{self.symbol}] 🔴 숏 포지션 진입 신호 발생!" # 진입 시도 시 메시지 반환
            else:
                # ✅ [핵심 수정] 진입 조건이 아닐 경우, '왜' 아닌지에 대한 요약 리포트를 생성하여 반환
                failed_long = []
                if not (long_breakout or long_support): failed_long.append("돌파/지지X")
                if not is_long_slope: failed_long.append("기울기X")
                if not is_trending: failed_long.append("추세강도X")
                if not is_power_long_candle: failed_long.append("파워캔들X")

                failed_short = []
                if not (short_breakout or short_resistance): failed_short.append("돌파/저항X")
                if not is_short_slope: failed_short.append("기울기X")
                if not is_trending: failed_short.append("추세강도X")
                if not is_power_short_candle: failed_short.append("파워캔들X")
                
                return f"[{self.symbol}] 분석 완료 | 롱 진입 불가 ❌ ({', '.join(failed_long)}) | 숏 진입 불가 ❌ ({', '.join(failed_short)})"

    async def _get_current_position(self):
        """
        거래소 API를 통해 현재 심볼의 포지션 정보를 직접 조회하는 헬퍼 메서드.
        """
        try:
            # ✅ [수정] 바이낸스 API 방식에 맞게 모든 포지션을 가져옵니다.
            positions = await self.exchange.fetch_positions()
            # 심볼에 해당하는 포지션 객체를 찾는다. 없으면 None.
            position = next((p for p in positions if p['symbol'] == self.symbol), None)
            # 계약 수량이 0보다 큰 유의미한 포지션만 반환
            if position and float(position.get('contracts', 0)) > 0:
                return position
        except Exception as e:
            logging.error(f"[{self.symbol}] 포지션 정보 조회 실패: {e}")
        return None

    async def execute_trade(self, side, price, reason='', qty=None, equity_for_sizing: float = 0.0):
        order = None
        try:
            # --- 1. 신규 포지션 진입 로직 ---
            if side in ['long', 'short']:
                if equity_for_sizing <= 0:
                    logging.warning(f"[{self.symbol}] 주문을 위한 가용 자산이 0 또는 그 이하입니다.")
                    return

                # 사용할 비용(증거금)과 레버리지를 적용한 포지션의 총 가치를 계산합니다.
                cost_to_use = equity_for_sizing * self.params['position_size_pct']
                position_value = cost_to_use * self.params['leverage']
                logging.info(f"[{self.symbol}] 주문 시도: 가용자산 ${equity_for_sizing:.2f}, 사용할 증거금 ${cost_to_use:.4f}, 포지션 가치 ${position_value:.2f}")

                # 계산된 포지션 가치가 거래소의 최소 주문 금액보다 작은지 확인합니다.
                if position_value < self.params.get('min_cost', 0.0):
                    logging.warning(f"[{self.symbol}] 포지션 가치(${position_value:.2f})가 최소 주문 금액(${self.params.get('min_cost', 0.0)})보다 작아 주문을 취소합니다.")
                    return

                # ✅ 바이낸스 API 특성을 고려한 '비용 기반' 주문 함수를 명시적으로 사용합니다.
                # 이를 통해 'quantity' 파라미터 관련 오류를 원천적으로 해결합니다.
                if side == 'long':
                    order = await self.exchange.create_market_buy_order_with_cost(self.symbol, cost_to_use)
                else: # side == 'short'
                    order = await self.exchange.create_market_sell_order_with_cost(self.symbol, cost_to_use)

            # --- 2. 기존 포지션 청산 로직 ---
            elif side == 'close':
                # 청산할 수량을 결정합니다 (부분 청산 또는 전체 청산).
                close_qty = qty if qty is not None else self.position_size
                if close_qty <= 0.000001: return
                
                # '수량'을 기준으로 청산 주문을 실행합니다.
                formatted_qty = self.exchange.amount_to_precision(self.symbol, close_qty)
                close_side = 'sell' if self.position_side == 'long' else 'buy'
                order = await self.exchange.create_market_order(self.symbol, close_side, formatted_qty)

            if not order:
                raise RuntimeError("주문 객체가 생성되지 않았습니다.")

            # --- 3. 주문 체결 검증 루프 ---
            # API 응답 지연을 고려하여, 주문이 완전히 체결될 때까지 반복 확인합니다.
            max_verify_attempts, verify_interval = 10, 1.5
            for attempt in range(max_verify_attempts):
                try:
                    fetched_order = await self.exchange.fetch_order(order['id'], self.symbol)
                    if fetched_order['status'] == 'closed':
                        logging.info(f"[{self.symbol}] 주문 체결 확인 완료 (ID: {order['id']})")
                        order = fetched_order
                        break
                except ccxt.OrderNotFound:
                    logging.warning(f"[{self.symbol}] 주문 ID를 아직 찾을 수 없음. 재시도...")
                await asyncio.sleep(verify_interval)
                if attempt == max_verify_attempts - 1:
                    raise RuntimeError(f"주문(ID: {order['id']})이 체결되지 않았습니다.")

            # --- 4. 시스템 내부 상태 업데이트 ---
            if side in ['long', 'short']:
                # 주문 체결 후, 실제 포지션 정보가 시스템에 반영될 때까지 재시도하며 기다립니다.
                current_pos = None
                max_pos_retries, pos_retry_delay = 10, 0.5
                for attempt in range(max_pos_retries):
                    current_pos = await self._get_current_position()
                    if current_pos: break
                    await asyncio.sleep(pos_retry_delay)
                
                # 포지션 정보가 성공적으로 확인되면, 내부 상태 변수를 모두 업데이트합니다.
                if current_pos:
                    self.in_position, self.position_side, self.entry_price = True, current_pos['side'], float(current_pos['entryPrice'])
                    self.position_size, self.position_size_usd = float(current_pos['contracts']), float(current_pos['notional'])
                    self.entry_time, self.entry_reason, self.tp1_taken = tu.get_utc_now(), reason, False
                    self.entry_atr = self.df.iloc[-1][f'ATRr_{self.params["atr_period"]}']
                    
                    # SL/TP 가격을 계산합니다.
                    if self.position_side == 'long':
                        self.sl_price = self.entry_price - (self.entry_atr * self.params['sl_atr_mult'])
                        self.tp1_price = self.entry_price + (self.entry_atr * self.params['tp1_atr_mult'])
                        self.tp2_price = self.entry_price + (self.entry_atr * self.params['tp2_atr_mult'])
                    else: # short
                        self.sl_price = self.entry_price + (self.entry_atr * self.params['sl_atr_mult'])
                        self.tp1_price = self.entry_price - (self.entry_atr * self.params['tp1_atr_mult'])
                        self.tp2_price = self.entry_price - (self.entry_atr * self.params['tp2_atr_mult'])
                    
                    msg = f"✅ [{self.symbol}] 진입 성공: {self.position_side.upper()} @ ${self.entry_price:,.4f}"
                    logging.info(msg)
                    await self.notifier.send_message(msg)
                    
                    # TP1 지정가 주문을 설정합니다.
                    try:
                        tp1_qty = self.position_size * (self.params['tp1_qty_pct'] / 100.0)
                        formatted_tp1_qty = self.exchange.amount_to_precision(self.symbol, tp1_qty)
                        tp1_side = 'sell' if self.position_side == 'long' else 'buy'
                        tp1_order = await self.exchange.create_limit_order(self.symbol, tp1_side, formatted_tp1_qty, self.tp1_price, {'postOnly': True})
                        self.tp1_order_id = tp1_order['id']
                        logging.info(f"[{self.symbol}] TP1 지정가 주문 설정 완료 (ID: {self.tp1_order_id})")
                    except Exception as e:
                        logging.error(f"[{self.symbol}] TP1 지정가 주문 설정 실패: {e}")
                        await self.execute_trade('close', self.entry_price, reason='TP1 Order Failed')
                else:
                    raise RuntimeError("주문은 체결되었으나 포지션 정보를 가져올 수 없습니다.")

            elif side == 'close':
                # 청산 시, 실현 손익(PnL)을 계산하고 공유 자산 정보를 업데이트합니다.
                exit_price = order['average']
                pnl_qty = qty if qty is not None else self.position_size
                pnl = (exit_price - self.entry_price) * pnl_qty if self.position_side == 'long' else (self.entry_price - exit_price) * pnl_qty
                await self.shared_equity.update(pnl)
                current_pos = await self._get_current_position()
                
                # 부분 익절(TP1)인 경우의 상태를 처리합니다.
                if reason == 'TP1 Partial':
                    if current_pos:
                        self.tp1_taken, self.position_size = True, float(current_pos['contracts'])
                        msg = f"💰 [{self.symbol}] 1차 익절, 남은 수량: {self.position_size}"
                        logging.info(msg)
                        await self.notifier.send_message(msg)
                        return # TP1 익절 후에는 함수 종료
                
                # 전체 청산인 경우의 상태를 처리하고, 거래 기록을 로그에 남깁니다.
                if not current_pos:
                    close_time_utc = tu.get_utc_now()
                    trade_log = {'Symbol': self.symbol, 'Realized PnL': pnl, 'Close Reason': reason}
                    asyncio.create_task(self.google_logger.log_trade(trade_log))
                    msg = f"⛔️ [{self.symbol}] 전체 청산 @ ${exit_price:,.4f} | PnL: ${pnl:,.2f}"
                    logging.info(msg)
                    await self.notifier.send_message(msg)
                    self._reset_position_state()
                else:
                    logging.error(f"🚨 [{self.symbol}] 전체 청산 시도 후 포지션 잔존: {current_pos.get('contracts', 'N/A')}")
        
        # --- 5. 모든 종류의 잠재적 오류 처리 ---
        except Exception as e:
            error_msg = f"🚨 [{self.symbol}] 주문 실행 오류: {e}"
            logging.error(error_msg, exc_info=True)
            await self.notifier.send_message(error_msg)

    def _reset_position_state(self):
        self.in_position, self.position_side, self.entry_price, self.position_size = False, None, 0.0, 0.0
        self.position_size_usd, self.entry_time, self.entry_reason = 0.0, None, ""
        self.entry_atr, self.sl_price, self.tp1_price, self.tp2_price, self.tp1_taken, self.tp1_order_id = 0.0, 0.0, 0.0, 0.0, False, None

    # ✅ [최종 수정] run 메서드를 Polling 방식으로 재구성
    async def run(self):
        try:
            # Polling 방식에서는 REST API를 사용하므로, 비동기 메서드로 호출
            await self.fetch_initial_data()
        except Exception as e:
            logging.error(f"[{self.symbol}] 치명적 에러로 전략 실행 중단: {e}", exc_info=True)
            await self.notifier.send_message(f"🚨 [{self.symbol}] 봇 시작 실패: {e}")
            return

        logging.info(f"[{self.symbol}] 초기 데이터 로드 성공, 폴링 루프를 시작합니다.")
        
        while True:
            try:
                # ✅ [추가] 자가 교정(Self-Healing) 로직
                current_pos = await self._get_current_position()
                if current_pos and not self.in_position:
                    logging.warning(f"[{self.symbol}] '유령 포지션' 발견! 상태를 강제 동기화합니다.")
                    self.in_position = True
                    self.position_side = current_pos['side']
                    self.entry_price = float(current_pos['entryPrice'])
                    self.position_size = float(current_pos['contracts'])
                elif not current_pos and self.in_position:
                    logging.warning(f"[{self.symbol}] 거래소에 포지션이 없어 내부 상태를 초기화합니다.")
                    self._reset_position_state()

                now = tu.get_utc_now()
                current_minute = now.minute
                timeframe_minutes = int(self.timeframe[:-1])
                minutes_to_next_candle = timeframe_minutes - (current_minute % timeframe_minutes)
                next_candle_time = (now + datetime.timedelta(minutes=minutes_to_next_candle)).replace(second=0, microsecond=0)
                target_time = next_candle_time + datetime.timedelta(seconds=10)
                if now >= target_time:
                    target_time += datetime.timedelta(minutes=timeframe_minutes)
                sleep_duration = (target_time - now).total_seconds()
                
                if not self.in_position:
                    logging.info(f"[{self.symbol}] 다음 데이터 조회를 위해 {sleep_duration:.1f}초 후 실행됩니다. (목표: {target_time.strftime('%H:%M:%S')} UTC)")
                await asyncio.sleep(sleep_duration)

                ohlcv_list = await self._safe_fetch_ohlcv_async(self.symbol, self.timeframe, limit=2)
                ticker = await self.exchange.fetch_ticker(self.symbol)
                live_price = ticker['last']
                
                if not ohlcv_list or len(ohlcv_list) < 2:
                    logging.warning(f"[{self.symbol}] 캔들 데이터 조회 실패. 다음 사이클로 넘어갑니다.")
                    continue

                last_closed_candle = ohlcv_list[1] 
                new_candle_timestamp = pd.to_datetime(last_closed_candle[0], unit='ms')

                if new_candle_timestamp > self.df.index[-1]:
                    logging.info(f"[{self.symbol}] 새로운 완성 캔들 감지: {new_candle_timestamp}")
                    new_row = pd.DataFrame([last_closed_candle], columns=['timestamp', 'open', 'high', 'low', 'close', 'volume'])
                    new_row.set_index(pd.to_datetime(new_row['timestamp'], unit='ms'), inplace=True)
                    self.df = pd.concat([self.df.iloc[1:], new_row.drop(columns=['timestamp'])])

                    if self.calculate_indicators():
                        # ✅ [수정] check_signals의 반환값을 받아서, 값이 있을 경우에만 로그 출력
                        analysis_result = await self.check_signals(live_price, self.shared_equity.get())
                        if analysis_result:
                            logging.info(analysis_result)
                
                elif self.in_position:
                    # ✅ 포지션 보유 시 청산 로직만 검사하므로 별도 로그 불필요 (check_signals가 None을 반환)
                    await self.check_signals(live_price, self.shared_equity.get())

            except Exception as e:
                logging.error(f"[{self.symbol}] 메인 루프 에러: {e}", exc_info=True)
                await self.notifier.send_message(f"🚨 [{self.symbol}] 봇 실행 중 에러 발생: {e}")
                await asyncio.sleep(60)

# --- main 함수 ---
async def main():
    # --- 환경 변수 로드 ---
    api_key = os.getenv('BINANCE_API_KEY')
    secret_key = os.getenv('BINANCE_SECRET_KEY')
    telegram_token = os.getenv('TELEGRAM_BOT_TOKEN')
    telegram_chat_id = os.getenv('TELEGRAM_CHAT_ID')
    google_creds_path = os.getenv('GOOGLE_SERVICE_ACCOUNT_FILE')
    google_sheet_key = os.getenv('GOOGLE_SHEET_KEY')
    gemini_api_key = os.getenv('GEMINI_API_KEY') # ✅ Gemini 키 로드


    # --- 전략 파라미터 ---
    # --- 전략 파라미터 ---
    params = {
        'strategy_name': 'EMA_Channel_PartialTP', 'ema_len': 100, 'atr_period': 14, 'atr_mult': 0.5, 'cci_period': 20,
        'cci_threshold': 125, 'slope_len': 5, 
        
        # ✅ [추가] Power Candle 파라미터 (파인스크립트와 동일하게 설정)
        'power_candle_lookback': 30,
        'power_candle_mult': 2.5,

        'sl_atr_mult': 3.0, 'tp1_atr_mult': 12.0, # 파인스크립트 값으로 수정
        'tp1_qty_pct': 50, 'tp2_atr_mult': 17.0,   # 파인스크립트 값으로 수정
        'leverage': 10, 'position_size_pct': 0.10
    }
    
    # --- 공유 객체 생성 ---
    exchange = ccxt.binance({'apiKey': api_key, 'secret': secret_key, 'options': {'defaultType': 'future'}})
    notifier = TelegramNotifier(token=telegram_token, chat_id=telegram_chat_id)
    google_logger = GoogleSheetLogger(credentials_path=google_creds_path, sheet_key=google_sheet_key)
    shared_equity = SharedEquity(initial_capital=1000.0)
    ai_assistant = AIAssistant(api_key=gemini_api_key) # ✅ AI 어시스턴트 객체 생성


    # --- 다중 자산 설정 ---
    symbols = ['TIA/USDC', 'SUI/USDC', 'SOL/USDC', 'ETH/USDC']
    timeframe = '5m'
    
    strategy_instances = []
    strategy_tasks = []

    # --- 각 자산에 대한 전략 인스턴스 및 태스크 생성 ---
    try:
        # ✅ [최종 수정] load_markets는 비동기 함수이므로 'await'가 반드시 필요합니다.
        await exchange.load_markets()
        
        for symbol in symbols:
            try:
                market = exchange.market(symbol)
                # ✅ [최종 수정] fapiPrivatePostLeverage 역시 비동기 함수이므로 'await'가 필요합니다.
                await exchange.fapiPrivatePostLeverage({'symbol': market['id'], 'leverage': params['leverage']})
                logging.info(f"[{symbol}] 레버리지를 {params['leverage']}배로 설정 완료.")
                
                min_cost = market.get('limits', {}).get('cost', {}).get('min', 0.0)
                min_amount = market.get('limits', {}).get('amount', {}).get('min', 0.0)
                if min_cost is None: min_cost = 0.0
                if min_amount is None: min_amount = 0.0

                symbol_params = params.copy() # 이 줄은 유지
                symbol_params['min_cost'] = float(min_cost) if min_cost is not None else 0.0
                symbol_params['min_amount'] = float(min_amount) if min_amount is not None else 0.0
                
                logging.info(f"[{symbol}] 포지션 진입 비율: {symbol_params['position_size_pct']:.2f}%") # 로그 메시지 수정
                logging.info(f"[{symbol}] 최소 주문 금액: ${symbol_params['min_cost']}, 최소 주문 수량: {symbol_params['min_amount']}")

                # 기존 params를 그대로 사용하는 symbol_params를 전달
                strategy = EmaChannelStrategy(exchange, symbol, timeframe, symbol_params, notifier, google_logger, shared_equity, ai_assistant)

                strategy_instances.append(strategy)
                strategy_tasks.append(asyncio.create_task(strategy.run()))
                # ✅ AI 어시스턴트를 전략 클래스에 전달
                strategy = EmaChannelStrategy(exchange, symbol, timeframe, symbol_params, notifier, google_logger, shared_equity, ai_assistant)
                strategy_instances.append(strategy)
                strategy_tasks.append(asyncio.create_task(strategy.run()))

            except Exception as e:
                logging.error(f"[{symbol}] 전략 설정 실패: {e}", exc_info=True)
                await notifier.send_message(f"🚨 [{symbol}] 전략 설정 실패! 원인: {e}")

    except Exception as e:
        logging.critical(f"거래소 정보 로드 실패. API 키 또는 네트워크 연결을 확인하세요: {e}")
        await notifier.send_message(f"🚨 봇 시작 실패! 거래소 정보 로드에 실패했습니다.")
        # ✅ .close()는 없으므로 그냥 종료
        return

    if not strategy_tasks:
        logging.critical("실행할 수 있는 전략이 하나도 없습니다. 봇을 종료합니다.")
        return

    # --- 대시보드 및 메인 루프 실행 ---
    dashboard = LiveDashboard(strategy_instances, shared_equity, exchange)
    dashboard.run()

    # ✅ AI 시장 브리핑을 위한 백그라운드 작업 정의
    async def periodic_market_briefing():
        # 프로그램 시작 시 즉시 1회 실행
        logging.info("AI 초기 시장 브리핑을 요청합니다...")
        initial_briefing = await ai_assistant.get_market_briefing(symbols)
        await notifier.send_message(initial_briefing)
        
        # 이후 6시간(21600초)마다 반복 실행
        while True:
            await asyncio.sleep(21600)
            logging.info("AI 정기 시장 브리핑을 요청합니다...")
            briefing = await ai_assistant.get_market_briefing(symbols)
            await notifier.send_message(briefing)

    # ✅ AI 브리핑 작업을 백그라운드에서 실행하도록 추가
    strategy_tasks.append(asyncio.create_task(periodic_market_briefing()))

    await notifier.send_message(f"🚀 멀티에셋 퀀트 시스템 가동 시작 🚀\n- 추적 자산: {', '.join(symbols)}\n- Dashboard: http://127.0.0.1:8050")
    
    try:
        await asyncio.gather(*strategy_tasks)
    finally:
        await notifier.send_message("🛑 멀티에셋 퀀트 시스템 종료 🛑")

if __name__ == "__main__":
    asyncio.run(main())