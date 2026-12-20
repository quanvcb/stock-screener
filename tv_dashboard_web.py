"""
GIAO DIỆN WEB DASHBOARD THEO DÕI BỘ LỌC CỔ PHIẾU TRADINGVIEW THỜI GIAN THỰC
Chạy lệnh: streamlit run tv_dashboard_web.py
Hỗ trợ 7 tiêu chí lọc kỹ thuật mạnh mẽ:
1. [ĐK 1 (Cũ)]: Tuần (1W) MACD cắt lên Signal Cam.
2. [ĐK 2 (Mới)]: Tuần MACD > Cam hướng lên, Hist đổi màu | Ngày Hist đổi màu, MACD hướng lên Cam.
3. [ĐK 3 (Mới thêm)]: Kết hợp Volume-Trend Order Block Engine & SR Breaks and Resets:
                     Tìm cổ phiếu theo Ngày đang ở điểm BREAK RES hoặc GẦN ĐÁY HỘP XANH (Hỗ trợ).
4. [ĐK 4 (Sắp Break Res)]: Cổ phiếu chưa Break Res nhưng đang nén lực trong/sát Hộp Đỏ kháng cự (<= 3.0%),
                           Nến Tuần & Ngày xanh, MACD > Signal (1W & 1D), Mua tuần >= 55%, Mua 5 phiên >= 60%, Vol5 >= 0.85x.
5. [ĐK 5 (Sắp Bùng Nổ)]: Như Gần Đáy Hộp Xanh (1W/1D, Nến Tuần & Ngày xanh, Buy hộp > 50%, không sát Hộp Đỏ),
                         không giới hạn mức tăng giá từ đáy Hộp Xanh và Vol hôm nay > 2x bình quân 10 phiên liền trước.
6. [ĐK 6 (Ngày đầu sóng >8%/3P)]: Hình thái 1 (Bứt phá): Nến Ngày & Tuần xanh, Vol > ngày liền trước, tăng >= 2.5%, đóng cửa top 30%, vượt đỉnh 5P, > SMA20, MACD > Sig, Hist 1D tăng.
7. [ĐK 7 (ĐK 3/6 Gần đáy hộp 1D)]: Chỉ xét ngày/cổ phiếu thỏa ĐK 6 hoặc ĐK 3 và có Hộp ChartPrime 1D hiện tại (Xanh/Đỏ);
                                        giá thấp nhất (Low) ngày hiện tại (T) phải là mức thấp nhất kể từ sau ngày đáy hộp
                                        (chưa có phiên nào sau đáy hộp thấp hơn Low[T]), sắp xếp từ gần nhất đến xa nhất.
"""

import streamlit as st
import pandas as pd
import numpy as np
import requests
import time
import importlib
import json
import os
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor
from requests.adapters import HTTPAdapter

import tv_screener_realtime

# Đảm bảo Streamlit Cloud nạp lại module phụ khi git pull hot-reload mà không reboot process
_tv_mod_file = getattr(tv_screener_realtime, "__file__", None)
if _tv_mod_file and os.path.exists(_tv_mod_file):
    _tv_mod_mtime = os.path.getmtime(_tv_mod_file)
    if getattr(tv_screener_realtime, "_loaded_mtime", None) != _tv_mod_mtime:
        importlib.reload(tv_screener_realtime)
        tv_screener_realtime._loaded_mtime = _tv_mod_mtime

from tv_screener_realtime import (
    VN_TZ,
    _calc_daily_stats_from_hourly,
    _calc_ema_macd,
    _get_cp_weekly,
    _get_tz,
    _is_month_buy_candle,
    check_condition_3_break_or_retest,
    check_condition_4_near_break_res,
    check_condition_5_explosive,
    check_condition_6_early_quality,
    check_condition_7_box_bottom_dk6,
    classify_filter_conditions,
    evaluate_macd_conditions,
    get_available_trading_dates,
    get_hist_color_4c,
    scan_historical_dates,
    scan_historical_hourly_bars,
)

COMPOSITE_ASSETS = [
    {"symbol": "GOLD", "tv_ticker": "TVC:GOLD", "desc": "Gold (Vàng thế giới)", "yf_ticker": "GC=F", "session_tz": "Asia/Ho_Chi_Minh"},
    {"symbol": "BTCUSD", "tv_ticker": "COINBASE:BTCUSD", "desc": "Bitcoin / US Dollar", "yf_ticker": "BTC-USD", "coinbase_pair": "BTC-USD", "session_tz": "Asia/Ho_Chi_Minh"},
    {"symbol": "DXY", "tv_ticker": "TVC:DXY", "desc": "U.S. Dollar Currency Index", "yf_ticker": "DX-Y.NYB", "session_tz": "Asia/Ho_Chi_Minh"},
    {"symbol": "VN30", "tv_ticker": "HOSE:VN30", "desc": "VN30 Index", "dchart_ticker": "VN30", "session_tz": "Asia/Ho_Chi_Minh"},
    {"symbol": "NDX", "tv_ticker": "NASDAQ:NDX", "desc": "NASDAQ-100 Index", "yf_ticker": "^NDX", "session_tz": "Asia/Ho_Chi_Minh"},
    {"symbol": "IXIC", "tv_ticker": "NASDAQ:IXIC", "desc": "NASDAQ Composite Index", "yf_ticker": "^IXIC", "session_tz": "Asia/Ho_Chi_Minh"},
]

TV_SCANNER_COLUMNS = [
    "name",                     # 0: Mã cổ phiếu / Tài sản
    "description",              # 1: Tên doanh nghiệp / Mô tả
    "close",                    # 2: Giá đóng cửa
    "change",                   # 3: % Thay đổi
    "volume",                   # 4: Khối lượng
    "MACD.macd",                # 5: MACD Ngày (1D)
    "MACD.signal",              # 6: Signal Ngày (1D)
    "MACD.hist",                # 7: Histogram Ngày (1D)
    "MACD.macd[1]",             # 8: MACD Ngày nến trước [1]
    "MACD.signal[1]",           # 9: Signal Ngày nến trước [1]
    "MACD.hist[1]",             # 10: Histogram Ngày nến trước [1]
    "MACD.macd[2]",             # 11: MACD Ngày nến [2]
    "MACD.signal[2]",           # 12: Signal Ngày nến [2]
    "MACD.hist[2]",             # 13: Histogram Ngày nến [2]
    "MACD.macd|1W",             # 14: MACD Tuần (1W)
    "MACD.signal|1W",           # 15: Signal Tuần (1W)
    "MACD.hist|1W",             # 16: Histogram Tuần (1W)
    "MACD.macd[1]|1W",          # 17: MACD Tuần nến trước [1]
    "MACD.signal[1]|1W",        # 18: Signal Tuần nến trước [1]
    "MACD.hist[1]|1W",          # 19: Histogram Tuần nến trước [1]
    "RSI",                      # 20: RSI
    "Recommend.All",            # 21: Xếp hạng kỹ thuật tổng hợp
    "Recommend.MA",             # 22: Đánh giá MA
    "Recommend.Other",          # 23: Đánh giá Dao động
    "open|1M",                  # 24: Giá mở cửa Tháng (1M)
    "close|1M",                 # 25: Giá đóng cửa Tháng (1M)
    "change|1M",                # 26: % Thay đổi Tháng (1M)
    "Recommend.All|1M"          # 27: Đánh giá Kỹ thuật Tháng (1M)
]

TV_SCANNER_1H_COLUMNS = [
    "name",                     # 0: Mã tài sản
    "description",              # 1: Mô tả
    "close|60",                 # 2: Giá đóng cửa 1H
    "change|60",                # 3: % Thay đổi 1H
    "volume|60",                # 4: Khối lượng 1H
    "MACD.macd|60",             # 5: MACD 1H
    "MACD.signal|60",           # 6: Signal 1H
    "MACD.hist|60",             # 7: Histogram 1H
    "MACD.macd[1]|60",          # 8: MACD 1H nến trước [1]
    "MACD.signal[1]|60",        # 9: Signal 1H nến trước [1]
    "MACD.hist[1]|60",          # 10: Histogram 1H nến trước [1]
    "MACD.macd",                # 11: MACD Ngày (1D)
    "MACD.signal",              # 12: Signal Ngày (1D)
    "MACD.hist",                # 13: Histogram Ngày (1D)
    "MACD.macd[1]",             # 14: MACD Ngày nến trước [1]
    "MACD.signal[1]",           # 15: Signal Ngày nến trước [1]
    "MACD.hist[1]",             # 16: Histogram Ngày nến trước [1]
    "RSI|60",                   # 17: RSI 1H
    "Recommend.All|60",         # 18: Xếp hạng kỹ thuật tổng hợp 1H
    "Recommend.MA|60",          # 19: Đánh giá MA 1H
    "Recommend.Other|60",       # 20: Đánh giá Dao động 1H
    "open|1W",                  # 21: Giá mở cửa Tuần (1W)
    "close|1W",                 # 22: Giá đóng cửa Tuần (1W)
    "change|1W",                # 23: % Thay đổi Tuần (1W)
    "Recommend.All|1W"          # 24: Đánh giá Kỹ thuật Tuần (1W)
]

# Cấu hình trang Streamlit
st.set_page_config(
    page_title="TradingView VN-Index Screener (Đa Chỉ Báo & Đa Khung)",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="expanded"
)

# Tùy chỉnh CSS giao diện chuyên nghiệp và tối ưu cho mobile
st.markdown("""
<style>
    .main-header {
        font-size: 22px;
        font-weight: 700;
        color: #1E88E5;
        margin-bottom: 4px;
    }
    .sub-header {
        font-size: 13px;
        color: #444;
        margin-bottom: 14px;
        line-height: 1.6;
    }
    .block-container {
        padding-top: 1.2rem;
        padding-bottom: 2rem;
    }
</style>
""", unsafe_allow_html=True)

def rating_to_text(val):
    if val is None:
        return "N/A"
    if val >= 0.5:
        return "Mua mạnh"
    elif val > 0.1:
        return "Mua"
    elif val <= -0.5:
        return "Bán mạnh"
    elif val < -0.1:
        return "Bán"
    else:
        return "Trung tính"

# Khởi tạo session TradingView
@st.cache_resource
def get_tv_session():
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://vn.tradingview.com/"
    })
    login_url = "https://www.tradingview.com/accounts/signin/"
    payload = {
        "username": "quanvcb@gmail.com",
        "password": "Quochien@2021",
        "remember": "true"
    }
    try:
        r = session.post(login_url, data=payload, timeout=10)
        if r.status_code == 200 and not r.json().get("error"):
            return session, "quan357 (Đã kết nối)"
    except Exception:
        pass
    return session, "Khách (Chế độ công khai)"

def fetch_daily_bars_parallel(symbols):
    now = int(time.time())
    from_t = now - 2500 * 86400
    sess = requests.Session()
    adapter = HTTPAdapter(pool_connections=32, pool_maxsize=32)
    sess.mount("https://", adapter)
    sess.headers.update({"User-Agent": "Mozilla/5.0"})

    def _fetch_one(sym):
        url = f"https://dchart-api.vndirect.com.vn/dchart/history?symbol={sym}&resolution=D&from={from_t}&to={now}"
        try:
            r = sess.get(url, timeout=7)
            d = r.json()
            if d.get("s") == "ok" and len(d.get("c", [])) >= 25:
                return sym, d
        except Exception:
            pass
        return sym, None

    bars_map = {}
    with ThreadPoolExecutor(max_workers=30) as executor:
        for sym, d in executor.map(_fetch_one, symbols):
            if d:
                bars_map[sym] = d
    return bars_map

@st.cache_data(ttl=3600)
def fetch_hose_symbol_catalog():
    """Lấy danh sách toàn bộ mã cổ phiếu sàn HOSE kèm tên doanh nghiệp."""
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://vn.tradingview.com/"
    })
    scan_url = "https://scanner.tradingview.com/vietnam/scan"
    payload = {
        "filter": [
            {"left": "exchange", "operation": "equal", "right": "HOSE"},
            {"left": "type", "operation": "equal", "right": "stock"}
        ],
        "options": {"lang": "vi"},
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": ["name", "description"],
        "range": [0, 500]
    }
    try:
        res = session.post(scan_url, json=payload, timeout=20)
        if res.status_code == 200:
            items = res.json().get("data", [])
            desc_map = {
                it["d"][0]: (it["d"][1] or "")
                for it in items
                if len(it.get("d", [])) >= 2 and it["d"][0]
            }
            if desc_map:
                try:
                    with open("hose_symbols_cache.json", "w", encoding="utf-8") as f:
                        json.dump(desc_map, f, ensure_ascii=False, indent=2)
                except Exception:
                    pass
                return desc_map
    except Exception:
        pass

    if os.path.exists("hose_symbols_cache.json"):
        try:
            with open("hose_symbols_cache.json", "r", encoding="utf-8") as f:
                data = json.load(f)
                if isinstance(data, dict) and data:
                    return data
        except Exception:
            pass

    if os.path.exists("screener_cache.json"):
        try:
            with open("screener_cache.json", "r", encoding="utf-8") as f:
                rows = json.load(f)
                return {r["Mã CP"]: r.get("Tên Doanh Nghiệp", "") for r in rows if r.get("Mã CP")}
        except Exception:
            pass
    return {}

@st.cache_data(ttl=1800)
def fetch_all_hose_daily_bars():
    """Tải và lưu cache dữ liệu nến ngày toàn sàn HOSE để lọc lịch sử nhanh."""
    desc_map = fetch_hose_symbol_catalog()
    if not desc_map:
        return {}, {}, []
    bars_map = fetch_daily_bars_parallel(list(desc_map.keys()))
    trading_dates = get_available_trading_dates(bars_map)
    return bars_map, desc_map, trading_dates

@st.cache_data(ttl=1800)
def fetch_historical_screener_data(target_dates_tuple):
    """Lọc cổ phiếu thỏa điều kiện trên tập ngày giao dịch quá khứ."""
    bars_map, desc_map, _ = fetch_all_hose_daily_bars()
    if not bars_map or not target_dates_tuple:
        return pd.DataFrame()
    return scan_historical_dates(bars_map, desc_map, list(target_dates_tuple))

def _fetch_yahoo_bars(sess, yf_sym, range_str="3y", interval="1d"):
    """Tải dữ liệu nến OHLCV (1d hoặc 1h) từ Yahoo Finance cho các chỉ số/tài sản quốc tế."""
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{yf_sym}?range={range_str}&interval={interval}"
    try:
        r = sess.get(url, timeout=12)
        if r.status_code != 200:
            return None
        res = r.json().get("chart", {}).get("result", [])
        if not res:
            return None
        meta = res[0].get("meta", {})
        tz_name = meta.get("exchangeTimezoneName")
        tz_obj = _get_tz(tz_name)
        ts = res[0].get("timestamp", [])
        quote = res[0].get("indicators", {}).get("quote", [{}])[0]
        opens = quote.get("open", [])
        highs = quote.get("high", [])
        lows = quote.get("low", [])
        closes = quote.get("close", [])
        vols = quote.get("volume", [])
        o_out, h_out, l_out, c_out, v_out, t_out = [], [], [], [], [], []
        is_hourly = (interval == "1h")
        for idx, t_val in enumerate(ts):
            if idx >= len(closes):
                break
            ov, hv, lv, cv = opens[idx], highs[idx], lows[idx], closes[idx]
            if ov is None or hv is None or lv is None or cv is None:
                continue
            if np.isnan(ov) or np.isnan(hv) or np.isnan(lv) or np.isnan(cv):
                continue
            vv = vols[idx] if idx < len(vols) and vols[idx] is not None else 0.0
            vv = float(vv) if not np.isnan(vv) else 0.0
            if is_hourly and ov == hv == lv == cv and vv == 0.0:
                dt_bar = datetime.fromtimestamp(int(t_val), tz=tz_obj)
                if dt_bar.minute not in (0, 30):
                    continue
            o_out.append(float(ov))
            h_out.append(float(hv))
            l_out.append(float(lv))
            c_out.append(float(cv))
            v_out.append(vv)
            t_out.append(int(t_val))
        if is_hourly and len(c_out) >= 2 and o_out[-1] == h_out[-1] == l_out[-1] == c_out[-1] and v_out[-1] == 0.0:
            o_out.pop()
            h_out.pop()
            l_out.pop()
            c_out.pop()
            v_out.pop()
            t_out.pop()
        if len(c_out) >= 25:
            return {"o": o_out, "h": h_out, "l": l_out, "c": c_out, "v": v_out, "t": t_out, "s": "ok", "tz": tz_name}
    except Exception:
        pass
    return None

def _fetch_yahoo_daily_bars(sess, yf_sym, range_str="3y"):
    """Tải dữ liệu nến ngày OHLCV từ Yahoo Finance cho các chỉ số/tài sản quốc tế."""
    return _fetch_yahoo_bars(sess, yf_sym, range_str=range_str, interval="1d")

def _fetch_coinbase_bars(sess, pair, granularity=3600, total_bars=4320):
    """Tải dữ liệu nến OHLCV (1H hoặc 1D) trực tiếp từ API công khai của Coinbase Exchange."""
    now = int(time.time())
    now_aligned = (now // granularity) * granularity + granularity
    chunk_span = 290 * granularity
    start_limit = now_aligned - total_bars * granularity
    windows = []
    end_t = now_aligned
    while end_t > start_limit:
        st_t = max(start_limit, end_t - chunk_span)
        windows.append((st_t, end_t))
        end_t = st_t

    def _get_chunk(w):
        st_t, en_t = w
        st_iso = datetime.fromtimestamp(st_t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        en_iso = datetime.fromtimestamp(en_t, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        url = (
            f"https://api.exchange.coinbase.com/products/{pair}/candles"
            f"?granularity={granularity}&start={st_iso}&end={en_iso}"
        )
        for attempt in range(3):
            try:
                r = sess.get(url, timeout=10)
                if r.status_code == 200:
                    data = r.json()
                    if isinstance(data, list):
                        return data
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(0.4 * (attempt + 1))
                    continue
            except Exception:
                time.sleep(0.2 * (attempt + 1))
                continue
            break
        return []

    by_t = {}
    with ThreadPoolExecutor(max_workers=4) as executor:
        for rows in executor.map(_get_chunk, windows):
            for row in rows:
                if len(row) < 6:
                    continue
                try:
                    t_val = int(row[0])
                    lo, hi, op, cl, vol = float(row[1]), float(row[2]), float(row[3]), float(row[4]), float(row[5])
                except Exception:
                    continue
                by_t[t_val] = (op, hi, lo, cl, vol)

    ts = sorted(by_t.keys())
    if len(ts) < 25:
        return None
    return {
        "o": [by_t[t][0] for t in ts],
        "h": [by_t[t][1] for t in ts],
        "l": [by_t[t][2] for t in ts],
        "c": [by_t[t][3] for t in ts],
        "v": [by_t[t][4] for t in ts],
        "t": ts,
        "s": "ok",
        "tz": "UTC",
    }

@st.cache_data(ttl=1800)
def fetch_composite_daily_bars():
    """Tải dữ liệu nến ngày cho bộ chỉ báo Tổng hợp: GOLD, BTCUSD, DXY, VN30, NDX, IXIC."""
    now = int(time.time())
    from_t = now - 1100 * 86400
    sess = requests.Session()
    adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
    sess.mount("https://", adapter)
    sess.headers.update({"User-Agent": "Mozilla/5.0"})

    def _fetch_asset(asset):
        sym = asset["symbol"]
        if "dchart_ticker" in asset:
            url = f"https://dchart-api.vndirect.com.vn/dchart/history?symbol={asset['dchart_ticker']}&resolution=D&from={from_t}&to={now}"
            try:
                r = sess.get(url, timeout=8)
                d = r.json()
                if d.get("s") == "ok" and len(d.get("c", [])) >= 25:
                    d["tz"] = asset.get("session_tz", "Asia/Ho_Chi_Minh")
                    return sym, d
            except Exception:
                pass
            return sym, None
        if "coinbase_pair" in asset:
            d = _fetch_coinbase_bars(sess, asset["coinbase_pair"], granularity=86400, total_bars=1095)
            if d:
                d["tz"] = asset.get("session_tz", "Asia/Ho_Chi_Minh")
                return sym, d
        d = _fetch_yahoo_daily_bars(sess, asset["yf_ticker"])
        if d:
            d["tz"] = asset.get("session_tz", "Asia/Ho_Chi_Minh")
        return sym, d

    bars_map = {}
    with ThreadPoolExecutor(max_workers=6) as executor:
        for sym, d in executor.map(_fetch_asset, COMPOSITE_ASSETS):
            if d:
                bars_map[sym] = d
    desc_map = {a["symbol"]: a["desc"] for a in COMPOSITE_ASSETS}
    trading_dates = get_available_trading_dates(bars_map)
    return bars_map, desc_map, trading_dates

@st.cache_data(ttl=900)
def fetch_composite_hourly_bars():
    """Tải dữ liệu nến 1 giờ (1H) cho bộ chỉ báo Tổng hợp: GOLD, BTCUSD, DXY, VN30, NDX, IXIC."""
    now = int(time.time())
    from_t = now - 180 * 86400
    sess = requests.Session()
    adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
    sess.mount("https://", adapter)
    sess.headers.update({"User-Agent": "Mozilla/5.0"})

    def _fetch_asset(asset):
        sym = asset["symbol"]
        if "dchart_ticker" in asset:
            url = f"https://dchart-api.vndirect.com.vn/dchart/history?symbol={asset['dchart_ticker']}&resolution=60&from={from_t}&to={now}"
            try:
                r = sess.get(url, timeout=8)
                d = r.json()
                if d.get("s") == "ok" and len(d.get("c", [])) >= 25:
                    o_f, h_f, l_f, c_f, v_f, t_f = [], [], [], [], [], []
                    for ov, hv, lv, cv, vv, tv in zip(d["o"], d["h"], d["l"], d["c"], d["v"], d["t"]):
                        if ov == hv == lv == cv and (vv or 0) == 0:
                            continue
                        o_f.append(float(ov))
                        h_f.append(float(hv))
                        l_f.append(float(lv))
                        c_f.append(float(cv))
                        v_f.append(float(vv or 0.0))
                        t_f.append(int(tv))
                    if len(c_f) >= 25:
                        return sym, {
                            "o": o_f, "h": h_f, "l": l_f, "c": c_f, "v": v_f, "t": t_f,
                            "s": "ok", "tz": asset.get("session_tz", "Asia/Ho_Chi_Minh"),
                        }
            except Exception:
                pass
            return sym, None
        if "coinbase_pair" in asset:
            d = _fetch_coinbase_bars(sess, asset["coinbase_pair"], granularity=3600, total_bars=180 * 24)
            if d:
                d["tz"] = asset.get("session_tz", "Asia/Ho_Chi_Minh")
                return sym, d
        d = _fetch_yahoo_bars(sess, asset["yf_ticker"], range_str="1y", interval="1h")
        if d:
            d["tz"] = asset.get("session_tz", "Asia/Ho_Chi_Minh")
        return sym, d

    bars_map = {}
    with ThreadPoolExecutor(max_workers=6) as executor:
        for sym, d in executor.map(_fetch_asset, COMPOSITE_ASSETS):
            if d:
                bars_map[sym] = d
    desc_map = {a["symbol"]: a["desc"] for a in COMPOSITE_ASSETS}
    trading_dates = get_available_trading_dates(bars_map)
    return bars_map, desc_map, trading_dates

@st.cache_data(ttl=1800)
def fetch_historical_composite_data(target_dates_tuple):
    """Lọc và lấy chỉ báo quá khứ cho bộ Tổng hợp (Khung ngày 1D)."""
    bars_map, desc_map, _ = fetch_composite_daily_bars()
    if not bars_map or not target_dates_tuple:
        return pd.DataFrame()
    tv_sym_map = {a["symbol"]: a["tv_ticker"] for a in COMPOSITE_ASSETS}
    df = scan_historical_dates(
        bars_map,
        desc_map,
        list(target_dates_tuple),
        price_scale=1.0,
        keep_all=True,
        allow_zero_vol=True,
        tv_symbol_map=tv_sym_map,
    )
    if not df.empty:
        order_map = {a["symbol"]: idx for idx, a in enumerate(COMPOSITE_ASSETS)}
        df["_order"] = df["Mã CP"].map(lambda x: order_map.get(x, 99))
    return df

@st.cache_data(ttl=900)
def fetch_historical_composite_1h_data(target_dates_tuple):
    """Lọc và lấy chỉ báo quá khứ cho bộ Tổng hợp (Khung 1 giờ)."""
    hourly_bars_map, desc_map, _ = fetch_composite_hourly_bars()
    if not hourly_bars_map or not target_dates_tuple:
        return pd.DataFrame()
    daily_bars_map, _, _ = fetch_composite_daily_bars()
    tv_sym_map = {a["symbol"]: a["tv_ticker"] for a in COMPOSITE_ASSETS}
    tz_map = {a["symbol"]: a.get("session_tz") for a in COMPOSITE_ASSETS}
    df = scan_historical_hourly_bars(
        hourly_bars_map,
        daily_bars_map,
        desc_map,
        list(target_dates_tuple),
        price_scale=1.0,
        keep_all=True,
        allow_zero_vol=True,
        tv_symbol_map=tv_sym_map,
        session_tz_map=tz_map,
    )
    if not df.empty:
        order_map = {a["symbol"]: idx for idx, a in enumerate(COMPOSITE_ASSETS)}
        df["_order"] = df["Mã CP"].map(lambda x: order_map.get(x, 99))
    return df

def _evaluate_scanner_row(d, sym, desc, tv_url, bars, keep_all=False, order_idx=None):
    """Đánh giá đầy đủ chỉ báo TradingView và 7 điều kiện lọc cho 1 mã cổ phiếu hoặc tài sản."""
    close = d[2]
    change = round(d[3], 2) if d[3] is not None else 0.0
    vol = int(d[4]) if d[4] is not None else 0
    o_m, c_m, chg_m, rec_m = d[24], d[25], d[26], d[27]

    # 0. ĐIỀU KIỆN CHUNG (ĐK 1-5): NẾN THÁNG PHẢI LÀ NẾN MUA (Riêng ĐK 6 & 7 xét cả khi Nến Tháng đỏ)
    is_month_buy = _is_month_buy_candle(o_m, c_m, chg_m, rec_m)
    if not keep_all and not is_month_buy and not (d[3] is not None and d[3] >= 1.4 and bars is not None):
        return None

    if is_month_buy:
        month_candle_desc = f"🟢 Mua ({chg_m:+.1f}%)" if chg_m is not None else "🟢 Mua"
    else:
        month_candle_desc = f"🔴 Bán ({chg_m:+.1f}%)" if chg_m is not None else "🔴 Bán"

    m_d, s_d, h_d = d[5], d[6], d[7]
    m_d1, s_d1, h_d1 = d[8], d[9], d[10]
    m_d2, s_d2, h_d2 = d[11], d[12], d[13]
    m_w, s_w, h_w = d[14], d[15], d[16]
    m_w1, s_w1, h_w1 = d[17], d[18], d[19]
    rsi = round(d[20], 2) if d[20] is not None else 0.0

    # 1 & 2. ĐIỀU KIỆN 1 (CŨ) & ĐIỀU KIỆN 2 (MỚI)
    if is_month_buy:
        cond_old, cond_new, day_detail = evaluate_macd_conditions(
            m_w, s_w, h_w, m_w1, s_w1, h_w1, m_d, s_d, h_d, m_d1, h_d1, h_d2
        )
    else:
        cond_old, cond_new, day_detail = False, False, "Nến tháng đỏ (Riêng ĐK 6 & 7)"

    # 3, 4, 5, 6 & 7. Volume-Trend OB & SR, Nhận diện ngày đầu ĐK 6 & ĐK 7
    cond_sr_ob = False
    sr_ob_type = ""
    sr_ob_info = {}
    sr_ob_detail = ""
    cond_near_break = False
    near_break_detail = ""
    cond_explosive = False
    exp_info = {}
    explosive_detail = ""
    cond_early_rev = False
    early_rev_type = ""
    early_info = {}
    early_rev_detail = ""
    cond_dk7 = False
    dk7_box_color = ""
    dk7_dist_pct = None
    dk7_detail = ""

    if bars:
        if is_month_buy:
            is_match, info = check_condition_3_break_or_retest(bars)
            if is_match:
                cond_sr_ob = True
                sr_ob_type = info.get("type", "")
                sr_ob_info = info
                sr_ob_detail = info.get("desc", "")
            is_near, near_info = check_condition_4_near_break_res(
                bars, m_w=m_w, s_w=s_w, m_d=m_d, s_d=s_d
            )
            if is_near:
                cond_near_break = True
                near_break_detail = near_info.get("desc", "")
            is_exp, exp_info = check_condition_5_explosive(bars)
            if is_exp:
                cond_explosive = True
                explosive_detail = exp_info.get("desc", "")
        is_early, early_info = check_condition_6_early_quality(bars)
        if is_early:
            cond_early_rev = True
            early_rev_type = early_info.get("type", "")
            early_rev_detail = early_info.get("desc", "")
        if cond_early_rev or cond_sr_ob:
            is_dk7, dk7_info = check_condition_7_box_bottom_dk6(
                bars,
                precomputed_cond6=(cond_early_rev, early_info),
                precomputed_cond3=(cond_sr_ob, sr_ob_info),
            )
            if is_dk7:
                cond_dk7 = True
                dk7_box_color = dk7_info.get("box_color", "")
                dk7_dist_pct = dk7_info.get("dist_min_pct")
                dk7_detail = dk7_info.get("desc", "")

    filter_cond_badge, filter_cond_key, cond_rank = classify_filter_conditions(
        cond_old, cond_new, cond_sr_ob, sr_ob_type, cond_near_break, cond_explosive, cond_early_rev, cond_dk7
    )
    if filter_cond_badge is None:
        if not keep_all:
            return None
        filter_cond_badge = "📊 Theo dõi"
        filter_cond_key = "watch"
        cond_rank = 100

    rec_all = rating_to_text(d[21])
    if "Mua mạnh" in rec_all:
        rec_badge = "🟢 Mua mạnh"
    elif "Mua" in rec_all:
        rec_badge = "🟢 Mua"
    elif "Bán mạnh" in rec_all:
        rec_badge = "🔴 Bán mạnh"
    elif "Bán" in rec_all:
        rec_badge = "🔴 Bán"
    else:
        rec_badge = "🟡 Trung tính"

    ma_osc_str = f"MA: {rating_to_text(d[22])}, Dao động: {rating_to_text(d[23])}"

    if keep_all and (not day_detail or day_detail.startswith("Nến tháng đỏ")):
        if m_d is not None and s_d is not None and h_d is not None and h_d1 is not None and h_d2 is not None:
            c_d = get_hist_color_4c(h_d, h_d1)
            c_d1 = get_hist_color_4c(h_d1, h_d2)
            pos_str = "Trên cam" if m_d > s_d else "Dưới cam"
            day_detail_out = f"{c_d1} ➔ {c_d} ({pos_str})"
        else:
            day_detail_out = day_detail if day_detail else "Chưa có tín hiệu"
    else:
        day_detail_out = day_detail if day_detail else "Tuần cắt lên"

    row = {
        "Mã CP": sym,
        "ĐK Lọc": filter_cond_badge,
        "Nến Tháng": month_candle_desc,
        "cond_key": filter_cond_key,
        "cond_rank": cond_rank,
        "is_sr": cond_sr_ob,
        "sr_type": sr_ob_type,
        "is_near_break": cond_near_break,
        "is_explosive": cond_explosive,
        "is_early_rev": cond_early_rev,
        "early_rev_type": early_rev_type,
        "is_dk7": cond_dk7,
        "dk7_box_color": dk7_box_color,
        "dk7_dist_pct": dk7_dist_pct,
        "is_new": cond_new,
        "is_old": cond_old,
        "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)": sr_ob_detail if sr_ob_detail else "Chưa xuất hiện",
        "Chi tiết ĐK 4 (Sắp Break Res)": near_break_detail if near_break_detail else "Chưa xuất hiện",
        "Chi tiết ĐK 5 (Sắp Bùng Nổ)": explosive_detail if explosive_detail else "Chưa xuất hiện",
        "Chi tiết ĐK 6 (Đảo chiều sớm / ST)": early_rev_detail if early_rev_detail else "Chưa xuất hiện",
        "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1D)": dk7_detail if dk7_detail else "Chưa xuất hiện",
        "Xếp hạng kỹ thuật": rec_badge,
        "Đánh giá MA / Dao động": ma_osc_str,
        "Xem Biểu đồ TV": tv_url,
        "Giá (đ)": close,
        "Thay đổi (%)": change,
        "Khối lượng": vol,
        "MACD (1W)": round(m_w, 2) if m_w is not None else 0.0,
        "Signal (1W)": round(s_w, 2) if s_w is not None else 0.0,
        "Histogram (1W)": round(h_w, 2) if h_w is not None else 0.0,
        "MACD (1D)": round(m_d, 2) if m_d is not None else 0.0,
        "Signal (1D)": round(s_d, 2) if s_d is not None else 0.0,
        "Histogram (1D)": round(h_d, 2) if h_d is not None else 0.0,
        "Chi tiết Ngày": day_detail_out,
        "RSI": rsi,
        "Tên Doanh Nghiệp": desc,
    }
    if order_idx is not None:
        row["_order"] = order_idx
    return row

# Hàm lấy dữ liệu bộ lọc TradingView Scanner API đa điều kiện (có cache 60s)
@st.cache_data(ttl=60)
def fetch_screener_data():
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://vn.tradingview.com/"
    })

    scan_url = "https://scanner.tradingview.com/vietnam/scan"
    payload = {
        "filter": [
            {"left": "exchange", "operation": "equal", "right": "HOSE"},
            {"left": "type", "operation": "equal", "right": "stock"}
        ],
        "options": {"lang": "vi"},
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": TV_SCANNER_COLUMNS,
        "range": [0, 500]
    }

    try:
        res = session.post(scan_url, json=payload, timeout=20)
        if res.status_code == 200:
            data = res.json()
            items = data.get("data", [])

            active_symbols = [
                it["d"][0] for it in items
                if len(it.get("d", [])) >= 28 and it["d"][0] and it["d"][4] and it["d"][4] >= 10000
                and (
                    _is_month_buy_candle(it["d"][24], it["d"][25], it["d"][26], it["d"][27])
                    or (it["d"][3] is not None and it["d"][3] >= 1.4)
                )
            ]
            daily_bars_map = fetch_daily_bars_parallel(active_symbols)

            records = []
            for item in items:
                d = item.get("d", [])
                if len(d) < 28:
                    continue
                sym = d[0]
                row = _evaluate_scanner_row(
                    d=d,
                    sym=sym,
                    desc=d[1],
                    tv_url=f"https://vn.tradingview.com/chart/xKsA49eB/?symbol=HOSE:{sym}",
                    bars=daily_bars_map.get(sym),
                    keep_all=False,
                )
                if row is not None:
                    records.append(row)
            if records:
                try:
                    cache_str = json.dumps(records, ensure_ascii=False, indent=2)
                    with open("screener_cache.json", "w", encoding="utf-8") as f:
                        f.write(cache_str)
                except Exception:
                    pass
                return pd.DataFrame(records)
    except Exception:
        pass

    # Tự động nạp dữ liệu cache dự phòng nếu kết nối mạng từ server đám mây bị nghẽn
    try:
        if os.path.exists("screener_cache.json"):
            return pd.read_json("screener_cache.json")
    except Exception:
        pass

    return pd.DataFrame()

@st.cache_data(ttl=60)
def fetch_composite_screener_data():
    """Lấy các chỉ báo realtime của bộ Tổng hợp: GOLD, BTCUSD, DXY, VN30, NDX, IXIC."""
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://vn.tradingview.com/"
    })

    scan_url = "https://scanner.tradingview.com/global/scan"
    payload = {
        "options": {"lang": "vi"},
        "symbols": {
            "tickers": [a["tv_ticker"] for a in COMPOSITE_ASSETS],
            "query": {"types": []},
        },
        "columns": TV_SCANNER_COLUMNS,
    }

    try:
        res = session.post(scan_url, json=payload, timeout=20)
        if res.status_code == 200:
            items = res.json().get("data", [])
            item_by_tv = {it.get("s"): it.get("d", []) for it in items if len(it.get("d", [])) >= 28}
            bars_map, _, _ = fetch_composite_daily_bars()

            records = []
            for idx, asset in enumerate(COMPOSITE_ASSETS):
                d = item_by_tv.get(asset["tv_ticker"])
                if not d:
                    continue
                sym = asset["symbol"]
                desc = d[1] or asset["desc"]
                row = _evaluate_scanner_row(
                    d=d,
                    sym=sym,
                    desc=desc,
                    tv_url=f"https://vn.tradingview.com/chart/xKsA49eB/?symbol={asset['tv_ticker']}",
                    bars=bars_map.get(sym),
                    keep_all=True,
                    order_idx=idx,
                )
                if row is not None:
                    records.append(row)
            if records:
                try:
                    cache_str = json.dumps(records, ensure_ascii=False, indent=2)
                    with open("composite_screener_cache.json", "w", encoding="utf-8") as f:
                        f.write(cache_str)
                except Exception:
                    pass
                return pd.DataFrame(records)
    except Exception:
        pass

    try:
        if os.path.exists("composite_screener_cache.json"):
            return pd.read_json("composite_screener_cache.json")
    except Exception:
        pass

    return pd.DataFrame()

def _evaluate_scanner_1h_row(d, sym, desc, tv_url, hourly_bars, daily_bars, session_tz=None, keep_all=True, order_idx=None):
    """Đánh giá đầy đủ chỉ báo TradingView và 7 điều kiện lọc theo khung 1 Giờ (1H / 1D / 1W)."""
    close = d[2]
    change = round(d[3], 2) if d[3] is not None else 0.0
    vol = int(d[4]) if d[4] is not None else (int(hourly_bars["v"][-1]) if hourly_bars and hourly_bars.get("v") else 0)
    o_w, c_w, chg_w, rec_w = d[21], d[22], d[23], d[24]

    # 0. ĐIỀU KIỆN CHUNG (ĐK 1-5): NẾN TUẦN (1W) PHẢI LÀ NẾN MUA (Riêng ĐK 6 & 7 xét cả khi Nến Tuần đỏ)
    is_week_buy = _is_month_buy_candle(o_w, c_w, chg_w, rec_w)
    if not keep_all and not is_week_buy and not (d[3] is not None and d[3] >= 0.5 and hourly_bars is not None):
        return None

    if is_week_buy:
        week_candle_desc = f"🟢 Mua ({chg_w:+.1f}%)" if chg_w is not None else "🟢 Mua"
    else:
        week_candle_desc = f"🔴 Bán ({chg_w:+.1f}%)" if chg_w is not None else "🔴 Bán"

    m_h, s_h, h_h = d[5], d[6], d[7]
    m_h1, s_h1, h_h1 = d[8], d[9], d[10]
    m_d, s_d, h_d = d[11], d[12], d[13]
    m_d1, s_d1, h_d1 = d[14], d[15], d[16]
    rsi = round(d[17], 2) if d[17] is not None else 0.0

    h_h2 = None
    if hourly_bars and len(hourly_bars.get("c", [])) >= 3 and h_h1 is not None:
        _, _, hh_bars = _calc_ema_macd(hourly_bars["c"])
        h_h2 = float(h_h1) - (float(hh_bars[-2]) - float(hh_bars[-3]))

    # 1 & 2. ĐIỀU KIỆN 1 (CŨ) & ĐIỀU KIỆN 2 (MỚI) tương ứng (1D thay 1W, 1H thay 1D)
    if is_week_buy:
        cond_old, cond_new, hour_detail = evaluate_macd_conditions(
            m_d, s_d, h_d, m_d1, s_d1, h_d1, m_h, s_h, h_h, m_h1, h_h1, h_h2
        )
    else:
        cond_old, cond_new, hour_detail = False, False, "Nến tuần đỏ (Riêng ĐK 6 & 7)"

    # 3, 4, 5, 6 & 7 trên khung 1H (khung trên 1D)
    cond_sr_ob = False
    sr_ob_type = ""
    sr_ob_info = {}
    sr_ob_detail = ""
    cond_near_break = False
    near_break_detail = ""
    cond_explosive = False
    explosive_detail = ""
    cond_early_rev = False
    early_rev_type = ""
    early_info = {}
    early_rev_detail = ""
    cond_dk7 = False
    dk7_box_color = ""
    dk7_dist_pct = None
    dk7_detail = ""

    if hourly_bars:
        o_arr = np.asarray(hourly_bars["o"], dtype=float)
        h_arr = np.asarray(hourly_bars["h"], dtype=float)
        l_arr = np.asarray(hourly_bars["l"], dtype=float)
        c_arr = np.asarray(hourly_bars["c"], dtype=float)
        v_arr = np.asarray(hourly_bars["v"], dtype=float)
        t_arr = hourly_bars.get("t", [])
        tz_obj = _get_tz(session_tz or hourly_bars.get("tz"))
        d_stats = _calc_daily_stats_from_hourly(
            o_arr, h_arr, l_arr, c_arr, v_arr, t_arr,
            daily_bars=daily_bars, session_tz=tz_obj
        )
        cp_d = _get_cp_weekly(d_stats["df_d"])

        if is_week_buy:
            is_match, info = check_condition_3_break_or_retest(
                hourly_bars,
                timing_label="Đúng nến 1H nay",
                precomputed_w_stats=d_stats,
                precomputed_cp_w=cp_d,
                base_tf="1H",
                daily_bars=daily_bars,
                session_tz=tz_obj,
            )
            if is_match:
                cond_sr_ob = True
                sr_ob_type = info.get("type", "")
                sr_ob_info = info
                sr_ob_detail = info.get("desc", "")
            is_near, near_info = check_condition_4_near_break_res(
                hourly_bars,
                m_w=m_d, s_w=s_d, m_d=m_h, s_d=s_h,
                precomputed_w_stats=d_stats,
                base_tf="1H",
                daily_bars=daily_bars,
                session_tz=tz_obj,
            )
            if is_near:
                cond_near_break = True
                near_break_detail = near_info.get("desc", "")
            is_exp, exp_info = check_condition_5_explosive(
                hourly_bars,
                precomputed_w_stats=d_stats,
                precomputed_cp_w=cp_d,
                base_tf="1H",
                daily_bars=daily_bars,
                session_tz=tz_obj,
            )
            if is_exp:
                cond_explosive = True
                explosive_detail = exp_info.get("desc", "")

        is_early, early_info = check_condition_6_early_quality(
            hourly_bars,
            precomputed_w_stats=d_stats,
            base_tf="1H",
            session_tz=tz_obj,
        )
        if is_early:
            cond_early_rev = True
            early_rev_type = early_info.get("type", "")
            early_rev_detail = early_info.get("desc", "")

        if cond_early_rev or cond_sr_ob:
            is_dk7, dk7_info = check_condition_7_box_bottom_dk6(
                hourly_bars,
                precomputed_cond6=(cond_early_rev, early_info),
                precomputed_cond3=(cond_sr_ob, sr_ob_info),
                precomputed_w_stats=d_stats,
                precomputed_cp_w=cp_d,
                base_tf="1H",
                daily_bars=daily_bars,
                session_tz=tz_obj,
            )
            if is_dk7:
                cond_dk7 = True
                dk7_box_color = dk7_info.get("box_color", "")
                dk7_dist_pct = dk7_info.get("dist_min_pct")
                dk7_detail = dk7_info.get("desc", "")

    filter_cond_badge, filter_cond_key, cond_rank = classify_filter_conditions(
        cond_old, cond_new, cond_sr_ob, sr_ob_type, cond_near_break, cond_explosive, cond_early_rev, cond_dk7
    )
    if filter_cond_badge is None:
        if not keep_all:
            return None
        filter_cond_badge = "📊 Theo dõi"
        filter_cond_key = "watch"
        cond_rank = 100

    rec_all = rating_to_text(d[18])
    if "Mua mạnh" in rec_all:
        rec_badge = "🟢 Mua mạnh"
    elif "Mua" in rec_all:
        rec_badge = "🟢 Mua"
    elif "Bán mạnh" in rec_all:
        rec_badge = "🔴 Bán mạnh"
    elif "Bán" in rec_all:
        rec_badge = "🔴 Bán"
    else:
        rec_badge = "🟡 Trung tính"

    ma_osc_str = f"MA: {rating_to_text(d[19])}, Dao động: {rating_to_text(d[20])}"

    if keep_all and (not hour_detail or hour_detail.startswith("Nến tuần đỏ")):
        if m_h is not None and s_h is not None and h_h is not None and h_h1 is not None and h_h2 is not None:
            c_h = get_hist_color_4c(h_h, h_h1)
            c_h1 = get_hist_color_4c(h_h1, h_h2)
            pos_str = "Trên cam" if m_h > s_h else "Dưới cam"
            hour_detail_out = f"{c_h1} ➔ {c_h} ({pos_str})"
        else:
            hour_detail_out = hour_detail if hour_detail else "Chưa có tín hiệu"
    else:
        hour_detail_out = hour_detail if hour_detail else "Ngày cắt lên"

    row = {
        "Mã CP": sym,
        "ĐK Lọc": filter_cond_badge,
        "Nến Tuần": week_candle_desc,
        "cond_key": filter_cond_key,
        "cond_rank": cond_rank,
        "is_sr": cond_sr_ob,
        "sr_type": sr_ob_type,
        "is_near_break": cond_near_break,
        "is_explosive": cond_explosive,
        "is_early_rev": cond_early_rev,
        "early_rev_type": early_rev_type,
        "is_dk7": cond_dk7,
        "dk7_box_color": dk7_box_color,
        "dk7_dist_pct": dk7_dist_pct,
        "is_new": cond_new,
        "is_old": cond_old,
        "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)": sr_ob_detail if sr_ob_detail else "Chưa xuất hiện",
        "Chi tiết ĐK 4 (Sắp Break Res)": near_break_detail if near_break_detail else "Chưa xuất hiện",
        "Chi tiết ĐK 5 (Sắp Bùng Nổ)": explosive_detail if explosive_detail else "Chưa xuất hiện",
        "Chi tiết ĐK 6 (Đảo chiều sớm / ST)": early_rev_detail if early_rev_detail else "Chưa xuất hiện",
        "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1H)": dk7_detail if dk7_detail else "Chưa xuất hiện",
        "Xếp hạng kỹ thuật": rec_badge,
        "Đánh giá MA / Dao động": ma_osc_str,
        "Xem Biểu đồ TV": tv_url,
        "Giá (đ)": close,
        "Thay đổi (%)": change,
        "Khối lượng": vol,
        "MACD (1D)": round(m_d, 2) if m_d is not None else 0.0,
        "Signal (1D)": round(s_d, 2) if s_d is not None else 0.0,
        "Histogram (1D)": round(h_d, 2) if h_d is not None else 0.0,
        "MACD (1H)": round(m_h, 2) if m_h is not None else 0.0,
        "Signal (1H)": round(s_h, 2) if s_h is not None else 0.0,
        "Histogram (1H)": round(h_h, 2) if h_h is not None else 0.0,
        "Chi tiết 1H": hour_detail_out,
        "RSI": rsi,
        "Tên Doanh Nghiệp": desc,
    }
    if order_idx is not None:
        row["_order"] = order_idx
    return row

@st.cache_data(ttl=60)
def fetch_composite_1h_screener_data():
    """Lấy các chỉ báo realtime theo khung 1 Giờ của bộ Tổng hợp: GOLD, BTCUSD, DXY, VN30, NDX, IXIC."""
    session = requests.Session()
    session.headers.update({
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Referer": "https://vn.tradingview.com/"
    })

    scan_url = "https://scanner.tradingview.com/global/scan"
    payload = {
        "options": {"lang": "vi"},
        "symbols": {
            "tickers": [a["tv_ticker"] for a in COMPOSITE_ASSETS],
            "query": {"types": []},
        },
        "columns": TV_SCANNER_1H_COLUMNS,
    }

    try:
        res = session.post(scan_url, json=payload, timeout=20)
        if res.status_code == 200:
            items = res.json().get("data", [])
            item_by_tv = {it.get("s"): it.get("d", []) for it in items if len(it.get("d", [])) >= 25}
            hourly_bars_map, _, _ = fetch_composite_hourly_bars()
            daily_bars_map, _, _ = fetch_composite_daily_bars()

            records = []
            for idx, asset in enumerate(COMPOSITE_ASSETS):
                d = item_by_tv.get(asset["tv_ticker"])
                if not d:
                    continue
                sym = asset["symbol"]
                desc = d[1] or asset["desc"]
                row = _evaluate_scanner_1h_row(
                    d=d,
                    sym=sym,
                    desc=desc,
                    tv_url=f"https://vn.tradingview.com/chart/xKsA49eB/?symbol={asset['tv_ticker']}",
                    hourly_bars=hourly_bars_map.get(sym),
                    daily_bars=daily_bars_map.get(sym),
                    session_tz=asset.get("session_tz"),
                    keep_all=True,
                    order_idx=idx,
                )
                if row is not None:
                    records.append(row)
            if records:
                try:
                    cache_str = json.dumps(records, ensure_ascii=False, indent=2)
                    with open("composite_screener_1h_cache.json", "w", encoding="utf-8") as f:
                        f.write(cache_str)
                except Exception:
                    pass
                return pd.DataFrame(records)
    except Exception:
        pass

    try:
        if os.path.exists("composite_screener_1h_cache.json"):
            return pd.read_json("composite_screener_1h_cache.json")
    except Exception:
        pass

    return pd.DataFrame()

# Khởi tạo Session
session, auth_status = get_tv_session()
today_vn = datetime.now(VN_TZ).date()

# Sidebar điều khiển
with st.sidebar:
    st.markdown("## 📊 **TradingView**")
    st.markdown("### ⚙️ Cấu Hình Bộ Lọc")
    filter_scope = st.radio(
        "🌐 Phạm vi lọc:",
        ["🇻🇳 Lọc theo cổ phiếu Việt Nam", "🌐 Lọc theo Tổng hợp"],
        index=0
    )
    is_composite = (filter_scope == "🌐 Lọc theo Tổng hợp")
    composite_tf = "📅 Khung ngày (1D)"
    if is_composite:
        composite_tf = st.radio(
            "⏱️ Khung thời gian (Tổng hợp):",
            ["📅 Khung ngày (1D)", "🕒 Khung giờ (1H)"],
            index=0
        )
    is_composite_hourly = is_composite and ("1H" in composite_tf)
    st.markdown(f"**Tài khoản:** `{auth_status}`")
    st.markdown(f"**Bố cục biểu đồ:** `Volume-Trend OB & SR Breaks`")
    
    st.markdown("---")
    st.markdown("### 📅 Lọc Theo Ngày")
    view_mode = st.radio(
        "Chế độ xem:",
        ["⚡ Thời gian thực (Hôm nay)", "📅 Xem lại 1 ngày cụ thể", "📆 Xem lại khoảng ngày"],
        index=0
    )

    selected_date = None
    start_date = None
    end_date = None
    if view_mode == "📅 Xem lại 1 ngày cụ thể":
        selected_date = st.date_input(
            "Chọn ngày cần xem lại:",
            value=today_vn - timedelta(days=1),
            max_value=today_vn,
            format="DD/MM/YYYY"
        )
    elif view_mode == "📆 Xem lại khoảng ngày":
        col_d1, col_d2 = st.columns(2)
        with col_d1:
            start_date = st.date_input(
                "Từ ngày:",
                value=today_vn - timedelta(days=7),
                max_value=today_vn,
                format="DD/MM/YYYY"
            )
        with col_d2:
            end_date = st.date_input(
                "Đến ngày:",
                value=today_vn,
                min_value=start_date,
                max_value=today_vn,
                format="DD/MM/YYYY"
            )

    st.markdown("---")
    
    if is_composite_hourly:
        cond_filter_options = [
            "Tất cả",
            "Chỉ ĐK 7 (ĐK 3/6 Gần đáy hộp 1H)",
            "Chỉ ĐK 6 (HT1: Bứt phá xu hướng + Vol > nến 1H trước)",
            "Chỉ ĐK 5 (Sắp Bùng Nổ)",
            "Chỉ ĐK 4 (Sắp Break Res)",
            "Chỉ ĐK 3 (Break Res HOẶC Đáy Hộp Xanh)",
            "Chỉ Điểm Break Res (ĐK 3)",
            "Chỉ Đáy Hộp Xanh (Ngày & 1H)",
            "Chỉ Đáy Hộp Xanh Ngày (1D)",
            "Chỉ Đáy Hộp Xanh Giờ (1H)",
            "Chỉ ĐK mới (Ngày MACD > Cam, 1H hướng lên)",
            "Chỉ ĐK cũ (Ngày MACD cắt lên Cam)",
            "Đạt từ 2 ĐK trở lên (Kết hợp)",
            "Chỉ Cả 3 ĐK (Siêu hội tụ)"
        ]
    else:
        cond_filter_options = [
            "Tất cả",
            "Chỉ ĐK 7 (ĐK 3/6 Gần đáy hộp 1D)",
            "Chỉ ĐK 6 (HT1: Bứt phá xu hướng + Vol > phiên trước)",
            "Chỉ ĐK 5 (Sắp Bùng Nổ)",
            "Chỉ ĐK 4 (Sắp Break Res)",
            "Chỉ ĐK 3 (Break Res HOẶC Đáy Hộp Xanh)",
            "Chỉ Điểm Break Res (ĐK 3)",
            "Chỉ Đáy Hộp Xanh (Tuần & Ngày)",
            "Chỉ Đáy Hộp Xanh Tuần (1W)",
            "Chỉ Đáy Hộp Xanh Ngày (1D)",
            "Chỉ ĐK mới (Tuần MACD > Cam, Ngày hướng lên)",
            "Chỉ ĐK cũ (Tuần MACD cắt lên Cam)",
            "Đạt từ 2 ĐK trở lên (Kết hợp)",
            "Chỉ Cả 3 ĐK (Siêu hội tụ)"
        ]
    cond_filter_opt = st.selectbox(
        "🎯 Lọc theo điều kiện:",
        cond_filter_options,
        index=0
    )

    auto_refresh = False
    refresh_rate = 30
    if view_mode == "⚡ Thời gian thực (Hôm nay)":
        auto_refresh = st.checkbox("🔄 Tự động cập nhật (Realtime)", value=False)
        refresh_rate = st.selectbox("Tần suất làm mới", [15, 30, 60, 120], index=1, format_func=lambda x: f"{x} giây")
    
    if is_composite:
        min_vol = st.number_input("Khối lượng tối thiểu:", min_value=0, value=0, step=100)
        search_sym = st.text_input("🔍 Tìm nhanh mã:").upper().strip()
    else:
        min_vol = st.number_input("Khối lượng tối thiểu (CP):", min_value=0, value=0, step=5000)
        search_sym = st.text_input("🔍 Tìm nhanh mã CP:").upper().strip()
    
    if st.button("🚀 Quét Lại Ngay", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

is_historical = (view_mode != "⚡ Thời gian thực (Hôm nay)")
mode_status_text = f"⚡ Thời gian thực | Cập nhật: <b>{datetime.now(VN_TZ).strftime('%H:%M:%S - %d/%m/%Y')}</b>"
notice_messages = []

if not is_historical:
    if is_composite_hourly:
        df_stocks = fetch_composite_1h_screener_data()
    elif is_composite:
        df_stocks = fetch_composite_screener_data()
    else:
        df_stocks = fetch_screener_data()
else:
    if is_composite_hourly:
        spinner_msg = "⏳ Đang tải & phân tích dữ liệu lịch sử khung 1 Giờ bộ Tổng hợp (GOLD, BTCUSD, DXY, VN30, NDX, IXIC)..."
        source_label = "Bộ Tổng hợp - Khung 1 Giờ (GOLD, BTCUSD, DXY, VN30, NDX, IXIC)"
    elif is_composite:
        spinner_msg = "⏳ Đang tải & phân tích dữ liệu lịch sử bộ Tổng hợp (GOLD, BTCUSD, DXY, VN30, NDX, IXIC)..."
        source_label = "Bộ Tổng hợp (GOLD, BTCUSD, DXY, VN30, NDX, IXIC)"
    else:
        spinner_msg = "⏳ Đang tải & phân tích dữ liệu lịch sử toàn sàn HOSE (lần đầu ~20 giây, các lần sau tức thì)..."
        source_label = "Dữ liệu nến lịch sử HOSE"
    with st.spinner(spinner_msg):
        if is_composite_hourly:
            _bars_map, _desc_map, trading_dates = fetch_composite_hourly_bars()
        elif is_composite:
            _bars_map, _desc_map, trading_dates = fetch_composite_daily_bars()
        else:
            _bars_map, _desc_map, trading_dates = fetch_all_hose_daily_bars()
        effective_dates = []
        if not trading_dates:
            df_stocks = pd.DataFrame()
        elif view_mode == "📅 Xem lại 1 ngày cụ thể":
            if selected_date in trading_dates:
                effective_dates = [selected_date]
            else:
                prev_dates = [d for d in trading_dates if d <= selected_date]
                if prev_dates:
                    fallback_d = prev_dates[-1]
                    effective_dates = [fallback_d]
                    notice_messages.append(
                        ("info", f"ℹ️ Ngày **{selected_date.strftime('%d/%m/%Y')}** là ngày nghỉ / chưa có dữ liệu giao dịch. Đang hiển thị phiên gần nhất trước đó: **{fallback_d.strftime('%d/%m/%Y')}**.")
                    )
            if effective_dates:
                mode_status_text = f"📅 Chế độ xem lại 1 ngày: <b>{effective_dates[0].strftime('%d/%m/%Y')}</b> | {source_label}"
        else:
            range_dates = [d for d in trading_dates if start_date <= d <= end_date]
            if len(range_dates) > 20:
                notice_messages.append(
                    ("info", f"ℹ️ Khoảng thời gian có **{len(range_dates)}** phiên giao dịch. Để đảm bảo tốc độ, hệ thống hiển thị **20 phiên gần nhất** ({range_dates[-20].strftime('%d/%m/%Y')} – {range_dates[-1].strftime('%d/%m/%Y')}).")
                )
                range_dates = range_dates[-20:]
            effective_dates = range_dates
            if effective_dates:
                mode_status_text = (
                    f"📆 Chế độ xem lại khoảng ngày: <b>{effective_dates[0].strftime('%d/%m/%Y')} – {effective_dates[-1].strftime('%d/%m/%Y')}</b> "
                    f"({len(effective_dates)} phiên giao dịch)"
                )
            else:
                mode_status_text = f"📆 Chế độ xem lại khoảng ngày: <b>{start_date.strftime('%d/%m/%Y')} – {end_date.strftime('%d/%m/%Y')}</b> (Không có phiên giao dịch)"

        if not effective_dates:
            df_stocks = pd.DataFrame()
        elif is_composite_hourly:
            df_stocks = fetch_historical_composite_1h_data(tuple(effective_dates))
        elif is_composite:
            df_stocks = fetch_historical_composite_data(tuple(effective_dates))
        else:
            df_stocks = fetch_historical_screener_data(tuple(effective_dates))

# Tiêu đề giao diện
if is_composite_hourly:
    st.markdown('<div class="main-header">🌐 BỘ LỌC TỔNG HỢP - KHUNG 1 GIỜ (GOLD, BTCUSD, DXY, VN30, NDX, IXIC) - TRADINGVIEW</div>', unsafe_allow_html=True)
elif is_composite:
    st.markdown('<div class="main-header">🌐 BỘ LỌC TỔNG HỢP (GOLD, BTCUSD, DXY, VN30, NDX, IXIC) - TRADINGVIEW</div>', unsafe_allow_html=True)
else:
    st.markdown('<div class="main-header">📈 BỘ LỌC CỔ PHIẾU REALTIME - TRADINGVIEW</div>', unsafe_allow_html=True)

if is_composite_hourly:
    st.markdown(f"""
<div class="sub-header">
    • <b>[CHẾ ĐỘ TỔNG HỢP - KHUNG 1 GIỜ (1H)]:</b> Áp dụng bộ lọc tương ứng khung 1 Ngày cho <b>GOLD, BTCUSD, DXY, VN30, NDX, IXIC</b> (dịch 1 bậc khung: <b>1M ➔ 1W</b>, <b>1W ➔ 1D</b>, <b>1D ➔ 1H</b>).<br>
    • <b>[ĐIỀU KIỆN CHUNG (ĐK 1–5)]:</b> Nến Tuần (1W) phải là <b>Nến Mua (Nến xanh / Tăng điểm)</b> <i>(Riêng ĐK 6 &amp; ĐK 7 xét cả khi Nến Tuần đỏ để bắt sớm điểm đảo chiều đáy)</i>.<br>
    • <b>[ĐK 1 (Cũ)]:</b> Ngày (1D) MACD Xanh cắt lên Signal Cam.<br>
    • <b>[ĐK 2 (Mới)]:</b> Ngày (1D) MACD Xanh hướng lên &amp; nằm trên Signal Cam, Histogram đổi màu | Giờ (1H) Histogram đổi màu, MACD Xanh hướng lên Signal Cam.<br>
    • <b>[ĐK 3 (MỚI)]:</b> Kết hợp <b>Volume-Trend Order Block Engine</b> &amp; <b>SR Breaks and Resets</b> (Tìm mã đang ở điểm <b>Break Res (1H)</b> hoặc <b>Gần Đáy Hộp Xanh Đã Hình Thành (1D/1H)</b>, Nến ngày &amp; 1H xanh, tổng khối lượng <b>Buy từ lúc tạo hộp &gt; 50%</b>).<br>
    • <b>[ĐK 4 (SẮP BREAK RES)]:</b> Cảnh báo sớm mã chưa Break Res (1H) nhưng đang nén lực <b>trong hoặc sát Hộp Đỏ 1H (&le; 3.0% tới mép trên)</b>, Nến Ngày &amp; 1H xanh, <b>MACD &gt; Signal (1D &amp; 1H)</b>, Mua ngày &ge; 55%, Mua 5 nến 1H &ge; 60%, Vol5 &ge; 0.85x.<br>
    • <b>[ĐK 5 (SẮP BÙNG NỔ)]:</b> Lấy theo điều kiện <b>Hộp Xanh (1D/1H)</b> (Nến Ngày &amp; 1H xanh, Mua ngày &ge; 45%, Buy hộp &gt; 50%, không sát Hộp Đỏ), <b>không giới hạn mức tăng giá</b> từ đáy hộp và <b>Vol nến 1H &gt; 2x bình quân 10 nến 1H liền trước</b>.<br>
    • <b>[ĐK 6 (BỨT PHÁ KHUNG 1H)]:</b> <b>Hình thái 1 - Bứt phá xu hướng</b>: Nến 1H &amp; Ngày xanh, <b>Vol &gt; nến 1H liền trước</b>, tăng &ge; 0.5%, đóng cửa top 30%, vượt đỉnh 5 nến 1H, &gt; SMA20 (1H), MACD (1H) &gt; Sig, Hist 1H tăng.<br>
    • <b>[ĐK 7 (ĐK 3/6 GẦN ĐÁY HỘP 1H)]:</b> Chỉ xét các nến/mã thỏa <b>ĐK 6 hoặc ĐK 3</b> và có <b>Hộp ChartPrime 1H hiện tại</b> (Xanh/Đỏ); giá thấp nhất (<b>Low</b>) nến 1H hiện tại (T) phải là <b>mức thấp nhất kể từ sau nến đáy hộp</b> và <b>sắp xếp từ gần nhất đến xa nhất</b>.<br>
    • {mode_status_text}
</div>
""", unsafe_allow_html=True)
else:
    composite_notice_html = (
        "    • <b>[CHẾ ĐỘ TỔNG HỢP]:</b> Theo dõi trực tiếp toàn bộ chỉ báo kỹ thuật "
        "(MACD 1W/1D, Histogram 4C, RSI, Xếp hạng TradingView &amp; ĐK 1–7) cho "
        "<b>GOLD, BTCUSD, DXY, VN30, NDX, IXIC</b>.<br>\n"
        if is_composite else ""
    )
    st.markdown(f"""
<div class="sub-header">
{composite_notice_html}    • <b>[ĐIỀU KIỆN CHUNG (ĐK 1–5)]:</b> Nến Tháng (1M) phải là <b>Nến Mua (Nến xanh / Tăng điểm)</b> <i>(Riêng ĐK 6 &amp; ĐK 7 xét cả khi Nến Tháng đỏ để bắt sớm điểm đảo chiều đáy)</i>.<br>
    • <b>[ĐK 1 (Cũ)]:</b> Tuần (1W) MACD Xanh cắt lên Signal Cam.<br>
    • <b>[ĐK 2 (Mới)]:</b> Tuần (1W) MACD Xanh hướng lên & nằm trên Signal Cam, Histogram đổi màu | Ngày (1D) Histogram đổi màu, MACD Xanh hướng lên Signal Cam.<br>
    • <b>[ĐK 3 (MỚI)]:</b> Kết hợp <b>Volume-Trend Order Block Engine</b> & <b>SR Breaks and Resets</b> (Tìm cổ phiếu đang ở điểm <b>Break Res</b> hoặc <b>Gần Đáy Hộp Xanh Đã Hình Thành (1W/1D)</b>, Nến tuần &amp; ngày xanh, tổng khối lượng <b>Buy từ ngày tạo hộp &gt; 50%</b>).<br>
    • <b>[ĐK 4 (SẮP BREAK RES)]:</b> Cảnh báo sớm cổ phiếu chưa Break Res nhưng đang nén lực <b>trong hoặc sát Hộp Đỏ (&le; 3.0% tới mép trên)</b>, Nến Tuần &amp; Ngày xanh, <b>MACD &gt; Signal (1W &amp; 1D)</b>, Mua tuần &ge; 55%, Mua 5 phiên &ge; 60%, Vol5 &ge; 0.85x.<br>
    • <b>[ĐK 5 (SẮP BÙNG NỔ)]:</b> Lấy theo điều kiện <b>Hộp Xanh (1W/1D)</b> (Nến Tuần &amp; Ngày xanh, Mua tuần &ge; 45%, Buy hộp &gt; 50%, không sát Hộp Đỏ), <b>không giới hạn mức tăng giá</b> từ đáy hộp và <b>Vol hôm nay &gt; 2x bình quân 10 phiên liền trước</b>.<br>
    • <b>[ĐK 6 (NGÀY ĐẦU SÓNG &gt;8%/3P)]:</b> <b>Hình thái 1 - Bứt phá xu hướng</b>: Nến Ngày &amp; Tuần xanh, <b>Vol &gt; ngày liền trước</b>, tăng &ge; 2.5%, đóng cửa top 30%, vượt đỉnh 5P, &gt; SMA20, MACD &gt; Sig, Hist 1D tăng.<br>
    • <b>[ĐK 7 (ĐK 3/6 GẦN ĐÁY HỘP 1D)]:</b> Chỉ xét các ngày/cổ phiếu thỏa <b>ĐK 6 hoặc ĐK 3</b> và có <b>Hộp ChartPrime 1D hiện tại</b> (Xanh/Đỏ); giá thấp nhất (<b>Low</b>) ngày hiện tại (T) phải là <b>mức thấp nhất kể từ sau ngày đáy hộp</b> (chưa có phiên sau đáy hộp có Low thấp hơn Low[T]) và <b>sắp xếp từ gần nhất đến xa nhất</b>.<br>
    • {mode_status_text}
</div>
""", unsafe_allow_html=True)

for lvl, msg in notice_messages:
    if lvl == "info":
        st.info(msg)

if df_stocks.empty:
    st.warning("⚠️ Không có mã nào thỏa mãn điều kiện trong thời gian đã chọn hoặc không tải được dữ liệu.")
else:
    if "is_near_break" not in df_stocks.columns:
        df_stocks["is_near_break"] = False
    if "Chi tiết ĐK 4 (Sắp Break Res)" not in df_stocks.columns:
        df_stocks["Chi tiết ĐK 4 (Sắp Break Res)"] = "Chưa xuất hiện"
    if "is_explosive" not in df_stocks.columns:
        df_stocks["is_explosive"] = False
    if "Chi tiết ĐK 5 (Sắp Bùng Nổ)" not in df_stocks.columns:
        df_stocks["Chi tiết ĐK 5 (Sắp Bùng Nổ)"] = "Chưa xuất hiện"
    if "is_early_rev" not in df_stocks.columns:
        df_stocks["is_early_rev"] = False
    if "early_rev_type" not in df_stocks.columns:
        df_stocks["early_rev_type"] = ""
    if "Chi tiết ĐK 6 (Đảo chiều sớm / ST)" not in df_stocks.columns:
        df_stocks["Chi tiết ĐK 6 (Đảo chiều sớm / ST)"] = "Chưa xuất hiện"
    if "is_dk7" not in df_stocks.columns:
        df_stocks["is_dk7"] = False
    if "dk7_box_color" not in df_stocks.columns:
        df_stocks["dk7_box_color"] = ""
    if "dk7_dist_pct" not in df_stocks.columns:
        df_stocks["dk7_dist_pct"] = np.nan
    dk7_col_name = "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1H)" if is_composite_hourly else "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1D)"
    if dk7_col_name not in df_stocks.columns:
        if "Chi tiết ĐK 7 (ĐK 6 Đáy hộp 1D)" in df_stocks.columns:
            df_stocks[dk7_col_name] = df_stocks["Chi tiết ĐK 7 (ĐK 6 Đáy hộp 1D)"]
        else:
            df_stocks[dk7_col_name] = "Chưa xuất hiện"

    # Lọc theo bộ chọn điều kiện sidebar
    if "Chỉ ĐK 7" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_dk7"] == True]
    elif "Chỉ ĐK 6" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_early_rev"] == True]
    elif "Chỉ ĐK 5" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_explosive"] == True]
    elif "Chỉ ĐK 4" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_near_break"] == True]
    elif "Chỉ ĐK 3" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_sr"] == True]
    elif "Chỉ Điểm Break Res" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Break Res")]
    elif "Chỉ Đáy Hộp Xanh (Tuần & Ngày)" in cond_filter_opt or "Chỉ Đáy Hộp Xanh (Ngày & 1H)" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"].str.contains("Gần Đáy Hộp Xanh", na=False))]
    elif "Chỉ Đáy Hộp Xanh Tuần" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Gần Đáy Hộp Xanh Tuần")]
    elif "Chỉ Đáy Hộp Xanh Giờ" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Gần Đáy Hộp Xanh 1H")]
    elif "Chỉ Đáy Hộp Xanh Ngày" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Gần Đáy Hộp Xanh Ngày")]
    elif "Chỉ ĐK mới" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_new"] == True]
    elif "Chỉ ĐK cũ" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_old"] == True]
    elif "Đạt từ 2 ĐK" in cond_filter_opt:
        cond_count = (
            df_stocks["is_old"].fillna(False).astype(int)
            + df_stocks["is_new"].fillna(False).astype(int)
            + df_stocks["is_sr"].fillna(False).astype(int)
            + df_stocks["is_near_break"].fillna(False).astype(int)
            + df_stocks["is_explosive"].fillna(False).astype(int)
            + df_stocks["is_early_rev"].fillna(False).astype(int)
        )
        df_stocks = df_stocks[cond_count >= 2]
    elif "Chỉ Cả 3 ĐK" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["cond_key"] == "all_3"]

    # Lọc theo thanh khoản và tìm kiếm
    if min_vol > 0:
        df_stocks = df_stocks[df_stocks["Khối lượng"] >= min_vol]
    if search_sym:
        df_stocks = df_stocks[df_stocks["Mã CP"].str.contains(search_sym)]

    # SẮP XẾP CỔ PHIẾU THEO THỨ TỰ:
    # - Nếu xem nhiều ngày: Ngày mới nhất lên đầu
    # - Thứ hạng điều kiện lọc (1 -> 11) -> Xếp hạng kỹ thuật -> RSI giảm dần
    rank_map = {
        "🟢 Mua mạnh": 1,
        "🟢 Mua": 2,
        "🟡 Trung tính": 3,
        "🔴 Bán": 4,
        "🔴 Bán mạnh": 5
    }
    df_stocks["_rank"] = df_stocks["Xếp hạng kỹ thuật"].map(lambda x: rank_map.get(x, 99))
    df_stocks["_dk7_dist"] = pd.to_numeric(df_stocks["dk7_dist_pct"], errors="coerce").fillna(999999.0)
    if is_composite:
        if "_order" not in df_stocks.columns:
            order_map = {a["symbol"]: idx for idx, a in enumerate(COMPOSITE_ASSETS)}
            df_stocks["_order"] = df_stocks["Mã CP"].map(lambda x: order_map.get(x, 99))
        if is_historical and "_date" in df_stocks.columns:
            df_stocks = df_stocks.sort_values(
                by=["_date", "cond_rank", "_order"],
                ascending=[False, True, True]
            ).reset_index(drop=True)
        else:
            df_stocks = df_stocks.sort_values(
                by=["cond_rank", "_order"],
                ascending=[True, True]
            ).reset_index(drop=True)
    elif "Chỉ ĐK 7" in cond_filter_opt:
        if is_historical and "_date" in df_stocks.columns:
            df_stocks = df_stocks.sort_values(
                by=["_date", "_dk7_dist", "cond_rank", "_rank", "RSI"],
                ascending=[False, True, True, True, False]
            ).reset_index(drop=True)
        else:
            df_stocks = df_stocks.sort_values(
                by=["_dk7_dist", "cond_rank", "_rank", "RSI"],
                ascending=[True, True, True, False]
            ).reset_index(drop=True)
    elif is_historical and "_date" in df_stocks.columns:
        df_stocks = df_stocks.sort_values(
            by=["_date", "cond_rank", "_dk7_dist", "_rank", "RSI"],
            ascending=[False, True, True, True, False]
        ).reset_index(drop=True)
    else:
        df_stocks = df_stocks.sort_values(
            by=["cond_rank", "_dk7_dist", "_rank", "RSI"],
            ascending=[True, True, True, False]
        ).reset_index(drop=True)

    # Thống kê nhanh Metrics
    col1, col2, col3, col4, col5, col6, col7, col8, col9 = st.columns(9)
    unit_lbl = "lượt" if (is_historical and (view_mode == "📆 Xem lại khoảng ngày" or is_composite_hourly)) else "mã"
    with col1:
        if is_historical and (view_mode == "📆 Xem lại khoảng ngày" or is_composite_hourly):
            st.metric("Tổng Tín Hiệu Đạt", f"{len(df_stocks)} lượt ({df_stocks['Mã CP'].nunique()} mã)")
        elif is_composite:
            st.metric("Tổng Mã Theo Dõi", f"{len(df_stocks)} mã")
        else:
            st.metric("Tổng Số Cổ Phiếu Đạt", f"{len(df_stocks)} mã")
    with col2:
        br_count = len(df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Break Res")])
        st.metric("🚀 Break Res (ĐK 3)", f"{br_count} {unit_lbl}")
    with col3:
        near_count = len(df_stocks[df_stocks["is_near_break"] == True])
        st.metric("🎯 Sắp Break Res (ĐK 4)", f"{near_count} {unit_lbl}")
    with col4:
        exp_count = len(df_stocks[df_stocks["is_explosive"] == True])
        st.metric("💥 Sắp Bùng Nổ (ĐK 5)", f"{exp_count} {unit_lbl}")
    with col5:
        early_count = len(df_stocks[df_stocks["is_early_rev"] == True])
        st.metric("🎯 ĐK 6 (Nến đầu sóng)" if is_composite_hourly else "🎯 ĐK 6 (Ngày đầu sóng)", f"{early_count} {unit_lbl}")
    with col6:
        dk7_count = len(df_stocks[df_stocks["is_dk7"] == True])
        st.metric("💎 ĐK 7 (Đáy hộp 1H)" if is_composite_hourly else "💎 ĐK 7 (Đáy hộp 1D)", f"{dk7_count} {unit_lbl}")
    with col7:
        box_count = len(df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"].str.contains("Gần Đáy Hộp Xanh", na=False))])
        st.metric("🟢 Đáy Hộp Xanh (1D/1H)" if is_composite_hourly else "🟢 Đáy Hộp Xanh (1W/1D)", f"{box_count} {unit_lbl}")
    with col8:
        new_count = len(df_stocks[df_stocks["is_new"] == True])
        st.metric("🔵 ĐK Mới", f"{new_count} {unit_lbl}")
    with col9:
        old_count = len(df_stocks[df_stocks["is_old"] == True])
        st.metric("🟠 ĐK Cũ", f"{old_count} {unit_lbl}")

    st.markdown("---")

    # Thứ tự các cột hiển thị trong bảng
    if is_composite_hourly:
        col_order = (["Ngày"] if is_historical and "Ngày" in df_stocks.columns else []) + [
            "Mã CP",
            "ĐK Lọc",
            "Nến Tuần",
            "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)",
            "Chi tiết ĐK 4 (Sắp Break Res)",
            "Chi tiết ĐK 5 (Sắp Bùng Nổ)",
            "Chi tiết ĐK 6 (Đảo chiều sớm / ST)",
            "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1H)",
            "Xếp hạng kỹ thuật",
            "Đánh giá MA / Dao động",
            "Xem Biểu đồ TV",
            "Giá (đ)",
            "Thay đổi (%)",
        ] + (
            ["Giá mới nhất (đ)", "Sau tín hiệu (%)"]
            if is_historical and "Giá mới nhất (đ)" in df_stocks.columns
            else []
        ) + [
            "Khối lượng",
            "MACD (1D)",
            "Signal (1D)",
            "Histogram (1D)",
            "MACD (1H)",
            "Signal (1H)",
            "Histogram (1H)",
            "Chi tiết 1H",
            "RSI",
            "Tên Doanh Nghiệp"
        ]
    else:
        col_order = (["Ngày"] if is_historical and "Ngày" in df_stocks.columns else []) + [
            "Mã CP",
            "ĐK Lọc",
            "Nến Tháng",
            "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)",
            "Chi tiết ĐK 4 (Sắp Break Res)",
            "Chi tiết ĐK 5 (Sắp Bùng Nổ)",
            "Chi tiết ĐK 6 (Đảo chiều sớm / ST)",
            "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1D)",
            "Xếp hạng kỹ thuật",
            "Đánh giá MA / Dao động",
            "Xem Biểu đồ TV",
            "Giá (đ)",
            "Thay đổi (%)",
        ] + (
            ["Giá mới nhất (đ)", "Sau tín hiệu (%)"]
            if is_historical and "Giá mới nhất (đ)" in df_stocks.columns
            else []
        ) + [
            "Khối lượng",
            "MACD (1W)",
            "Signal (1W)",
            "Histogram (1W)",
            "MACD (1D)",
            "Signal (1D)",
        ] + (["Histogram (1D)"] if is_composite else []) + [
            "Chi tiết Ngày",
            "RSI",
            "Tên Doanh Nghiệp"
        ]

    column_config = {
        "Ngày": st.column_config.TextColumn("Thời gian (1H)" if is_composite_hourly else "Ngày", width=135 if is_composite_hourly else 95),
        "Mã CP": st.column_config.TextColumn("Mã" if is_composite else "Mã CP", width=85 if is_composite else 75),
        "ĐK Lọc": st.column_config.TextColumn("ĐK Lọc", width=380),
        "Nến Tháng": st.column_config.TextColumn("Nến Tháng", width=110),
        "Nến Tuần": st.column_config.TextColumn("Nến Tuần", width=110),
        "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)": st.column_config.TextColumn("Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)", width=245),
        "Chi tiết ĐK 4 (Sắp Break Res)": st.column_config.TextColumn("Chi tiết ĐK 4 (Sắp Break Res)", width=245),
        "Chi tiết ĐK 5 (Sắp Bùng Nổ)": st.column_config.TextColumn("Chi tiết ĐK 5 (Sắp Bùng Nổ)", width=255),
        "Chi tiết ĐK 6 (Đảo chiều sớm / ST)": st.column_config.TextColumn("Chi tiết ĐK 6 (Đảo chiều sớm / ST)", width=265),
        "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1D)": st.column_config.TextColumn("Chi tiết ĐK 7 (ĐK 3/6 Gần đáy hộp 1D)", width=310),
        "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1H)": st.column_config.TextColumn("Chi tiết ĐK 7 (ĐK 3/6 Gần đáy hộp 1H)", width=310),
        "Xếp hạng kỹ thuật": st.column_config.TextColumn("Xếp hạng kỹ thuật", width=125),
        "Đánh giá MA / Dao động": st.column_config.TextColumn("Đánh giá MA / Dao động", width=190),
        "Xem Biểu đồ TV": st.column_config.LinkColumn("TradingView", display_text="📊 Mở TV", width=95),
        "Giá (đ)": st.column_config.NumberColumn("Giá" if is_composite else "Giá (đ)", format="%.2f" if is_composite else "%d đ", width=105 if is_composite else 90),
        "Thay đổi (%)": st.column_config.NumberColumn("Thay đổi (%)", format="%.2f %%", width=95),
        "Giá mới nhất (đ)": st.column_config.NumberColumn("Giá mới nhất" if is_composite else "Giá mới nhất (đ)", format="%.2f" if is_composite else "%d đ", width=110),
        "Sau tín hiệu (%)": st.column_config.NumberColumn("Sau tín hiệu (%)", format="%+.2f %%", width=110),
        "Khối lượng": st.column_config.NumberColumn("Khối lượng", format="%d" if is_composite else "%d CP", width=110 if is_composite else 105),
        "MACD (1W)": st.column_config.NumberColumn("MACD (1W)", format="%.2f", width=90),
        "Signal (1W)": st.column_config.NumberColumn("Signal (1W)", format="%.2f", width=90),
        "Histogram (1W)": st.column_config.NumberColumn("Histogram (1W)", format="%.2f", width=95),
        "MACD (1D)": st.column_config.NumberColumn("MACD (1D)", format="%.2f", width=90),
        "Signal (1D)": st.column_config.NumberColumn("Signal (1D)", format="%.2f", width=90),
        "Histogram (1D)": st.column_config.NumberColumn("Histogram (1D)", format="%.2f", width=105),
        "MACD (1H)": st.column_config.NumberColumn("MACD (1H)", format="%.2f", width=90),
        "Signal (1H)": st.column_config.NumberColumn("Signal (1H)", format="%.2f", width=90),
        "Histogram (1H)": st.column_config.NumberColumn("Histogram (1H)", format="%.2f", width=105),
        "Chi tiết Ngày": st.column_config.TextColumn("Chi tiết Ngày", width=200 if is_composite else 180),
        "Chi tiết 1H": st.column_config.TextColumn("Chi tiết 1H", width=200),
        "RSI": st.column_config.NumberColumn("RSI", format="%.2f", width=80),
        "Tên Doanh Nghiệp": st.column_config.TextColumn("Tên Chỉ Số / Tài Sản" if is_composite else "Tên Doanh Nghiệp", width=220)
    }

    st.dataframe(
        df_stocks,
        column_order=col_order,
        column_config=column_config,
        use_container_width=True,
        hide_index=True
    )

    # Nút mở nhanh biểu đồ dạng grid (loại bỏ trùng mã khi xem nhiều ngày)
    st.markdown("### 🎯 Phím Tắt Mở Trực Tiếp Trên TradingView:")
    df_unique_syms = df_stocks.drop_duplicates(subset=["Mã CP"]).reset_index(drop=True)
    ticker_cols = st.columns(8)
    for idx, row in df_unique_syms.iterrows():
        col_idx = idx % 8
        with ticker_cols[col_idx]:
            sym = row["Mã CP"]
            url = row["Xem Biểu đồ TV"]
            st.link_button(f"📊 {sym}", url, use_container_width=True)

# Tự động refresh nếu được bật
if auto_refresh:
    time.sleep(refresh_rate)
    st.rerun()
