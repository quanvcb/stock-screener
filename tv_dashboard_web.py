"""
GIAO DIỆN WEB DASHBOARD THEO DÕI BỘ LỌC CỔ PHIẾU TRADINGVIEW THỜI GIAN THỰC
Chạy lệnh: streamlit run tv_dashboard_web.py
Hỗ trợ 3 tiêu chí lọc kỹ thuật mạnh mẽ:
1. [ĐK 1 (Cũ)]: Tuần (1W) MACD cắt lên Signal Cam.
2. [ĐK 2 (Mới)]: Tuần MACD > Cam hướng lên, Hist đổi màu | Ngày Hist đổi màu, MACD hướng lên Cam.
3. [ĐK 3 (Mới thêm)]: Kết hợp Volume-Trend Order Block Engine & SR Breaks and Resets:
                     Tìm cổ phiếu theo Ngày đang ở điểm BREAK RES hoặc VỀ VÙNG DẤU CHẤM XANH (Hỗ trợ).
"""

import streamlit as st
import pandas as pd
import numpy as np
import requests
import time
import json
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor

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

def get_hist_color_4c(h, h_prev):
    """
    Xác định màu sắc của thanh Histogram theo quy tắc MACD 4 màu (4C):
    - Histogram >= 0: Xanh đậm (tăng), Xanh nhạt (giảm)
    - Histogram < 0: Đỏ đậm (giảm), Đỏ nhạt (tăng/co lại)
    """
    if h is None or h_prev is None:
        return "N/A"
    if h >= 0:
        return "Xanh đậm" if h >= h_prev else "Xanh nhạt"
    else:
        return "Đỏ đậm" if h <= h_prev else "Đỏ nhạt"

def _is_month_buy_candle(o_m, c_m, chg_m, rec_m):
    """Kiểm tra nến Tháng (1M) là nến mua (xanh / tăng điểm)."""
    if o_m is not None and c_m is not None:
        return (c_m >= o_m) or (chg_m is not None and chg_m >= 0) or (rec_m is not None and rec_m >= 0.1)
    if chg_m is not None:
        return (chg_m >= 0) or (rec_m is not None and rec_m >= 0.1)
    if rec_m is not None:
        return rec_m >= 0.1
    return False

def _pine_rma(series, length):
    """Tính RMA (Wilder's Smoothing) chuẩn Pine Script v5 cho ta.atr(length)."""
    arr = np.asarray(series, dtype=float)
    out = np.full(len(arr), np.nan)
    if len(arr) < length:
        return out
    out[length - 1] = np.mean(arr[:length])
    alpha = 1.0 / length
    for i in range(length, len(arr)):
        out[i] = alpha * arr[i] + (1.0 - alpha) * out[i - 1]
    return out

def _calc_chartprime_sr_boxes(o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0):
    """
    Tái lập chính xác 100% chỉ báo:
    'Support and Resistance (High Volume Boxes) [ChartPrime]' trên TradingView.
    """
    n = len(c)
    if n < 205:
        return None

    # Delta Volume (upAndDownVolume)
    vol_arr = np.zeros(n)
    is_buy = True
    for i in range(n):
        if c[i] > o[i]:
            is_buy = True
        elif c[i] < o[i]:
            is_buy = False
        vol_arr[i] = v[i] if is_buy else -v[i]

    vol_div = vol_arr / 2.5
    vol_hi = pd.Series(vol_div).rolling(vol_len).max().values
    vol_lo = pd.Series(vol_div).rolling(vol_len).min().values

    tr = np.empty(n)
    tr[0] = h[0] - l[0]
    tr[1:] = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    atr = _pine_rma(tr, 200)

    sup_lv = np.nan
    sup_lv1 = np.nan
    sup_bar = None
    sup_is_green = False
    res_lv = np.nan
    res_lv1 = np.nan
    res_bar = None
    res_is_green = False
    res_is_sup = False
    sup_is_res = False

    prev_l = np.nan
    prev_h = np.nan
    prev_sup_lv = np.nan
    prev_sup_lv1 = np.nan
    prev_res_lv = np.nan
    prev_res_lv1 = np.nan
    last_break_res = False
    last_break_res_lv = np.nan

    for i in range(n):
        piv_hi = np.nan
        piv_lo = np.nan
        if i >= 2 * lookback:
            p = i - lookback
            left_slice = c[p - lookback : p]
            right_slice = c[p + 1 : p + lookback + 1]
            if c[p] >= np.max(left_slice) and c[p] > np.max(right_slice):
                piv_hi = c[p]
            if c[p] <= np.min(left_slice) and c[p] < np.min(right_slice):
                piv_lo = c[p]

        w = atr[i] * box_width if not np.isnan(atr[i]) else np.nan

        if not np.isnan(piv_lo) and not np.isnan(vol_hi[i]) and vol_arr[i] > vol_hi[i] and not np.isnan(w):
            sup_lv = piv_lo
            sup_lv1 = sup_lv - w
            sup_bar = i - lookback
            sup_is_green = True

        if not np.isnan(piv_hi) and not np.isnan(vol_lo[i]) and vol_arr[i] < vol_lo[i] and not np.isnan(w):
            res_lv = piv_hi
            res_lv1 = res_lv + w
            res_bar = i - lookback
            res_is_green = False

        brekout_res = (not np.isnan(res_lv1) and not np.isnan(prev_res_lv1) and l[i] > res_lv1 and prev_l <= prev_res_lv1)
        res_holds = (not np.isnan(res_lv) and not np.isnan(prev_res_lv) and h[i] < res_lv and prev_h >= prev_res_lv)
        sup_holds = (not np.isnan(sup_lv) and not np.isnan(prev_sup_lv) and l[i] > sup_lv and prev_l <= prev_sup_lv)
        brekout_sup = (not np.isnan(sup_lv1) and not np.isnan(prev_sup_lv1) and h[i] < sup_lv1 and prev_h >= prev_sup_lv1)

        prev_res_is_sup = res_is_sup
        if brekout_sup:
            sup_is_green = False
            sup_is_res = True
        if sup_holds:
            sup_is_green = True
            sup_is_res = False
        if brekout_res:
            res_is_green = True
            res_is_sup = True
        if res_holds:
            res_is_green = False
            res_is_sup = False

        if i == n - 1:
            last_break_res = bool(brekout_res and not prev_res_is_sup)
            last_break_res_lv = res_lv

        prev_l = l[i]
        prev_h = h[i]
        prev_sup_lv = sup_lv
        prev_sup_lv1 = sup_lv1
        prev_res_lv = res_lv
        prev_res_lv1 = res_lv1

    green_boxes = []
    red_boxes = []
    if sup_bar is not None and not np.isnan(sup_lv1):
        box_entry = (float(sup_lv1), float(sup_lv), int(sup_bar), "sup")
        (green_boxes if sup_is_green else red_boxes).append(box_entry)
    if res_bar is not None and not np.isnan(res_lv):
        box_entry = (float(res_lv), float(res_lv1), int(res_bar), "res_flip")
        (green_boxes if res_is_green else red_boxes).append(box_entry)

    return {
        "break_res_now": last_break_res,
        "break_res_lv": float(last_break_res_lv) if not np.isnan(last_break_res_lv) else None,
        "green_boxes": green_boxes,
        "red_boxes": red_boxes,
    }

def _calc_in_box_volume(o_arr, h_arr, l_arr, c_arr, v_arr, bot, top):
    """Tính tổng khối lượng Buy/Sell của các nến nằm trong/chạm vùng hộp [bot, top]."""
    in_box = (h_arr >= bot) & (l_arr <= top)
    if not np.any(in_box):
        return 0.0, 0.0, 50.0, 0
    v_box = v_arr[in_box]
    c_box = c_arr[in_box]
    o_box = o_arr[in_box]
    buy_v = float(np.sum(v_box[c_box >= o_box]))
    sell_v = float(np.sum(v_box[c_box < o_box]))
    tot_v = buy_v + sell_v
    buy_pct = (buy_v / tot_v * 100.0) if tot_v > 0 else 50.0
    return buy_v, sell_v, buy_pct, int(np.sum(in_box))

def _is_blocked_by_red_boxes(price, box_bot, red_boxes):
    """Kiểm tra giá có đang nằm quá sát phía dưới Hộp Đỏ kháng cự không."""
    for red_bot, _red_top, _bar, _kind in red_boxes:
        if red_bot > price:
            if abs(price - red_bot) <= abs(price - box_bot):
                return True
            if (red_bot - price) / red_bot * 100 <= 3.0:
                return True
    return False

def check_condition_3_break_or_retest(bars):
    """
    Kiểm tra ĐIỀU KIỆN 3: Kết hợp Volume-Trend Order Block Engine &
    Support and Resistance (High Volume Boxes) [ChartPrime]:
    - TH1 - ĐIỂM BREAK RES: Đúng phiên xuất hiện nhãn 'Break Res' của ChartPrime (1D).
    - TH2 - GẦN ĐÁY HỘP XANH TUẦN: Có Hộp Xanh ChartPrime trên khung Tuần (1W),
      giá đóng cửa tuần gần đáy hộp (0-3.5%), nến tuần & ngày xanh, lực mua tuần >= 45%
      và tăng so với hôm qua, tổng Buy hộp theo nến ngày > 50%.
    - TH3 - GẦN ĐÁY HỘP XANH NGÀY: Có Hộp Xanh ChartPrime trên khung Ngày (1D),
      giá đóng cửa ngày gần đáy hộp (0-3.5%), nến tuần & ngày xanh, lực mua tuần >= 45%,
      tổng Buy hộp theo nến ngày > 50%.
    """
    if not bars or 'c' not in bars:
        return False, {}

    c = np.array(bars['c'], dtype=float)
    h = np.array(bars['h'], dtype=float)
    l = np.array(bars['l'], dtype=float)
    o = np.array(bars['o'], dtype=float)
    v = np.array(bars['v'], dtype=float)
    n = len(c)
    if n < 25:
        return False, {}

    # --- 1. CHỈ BÁO VOLUME-TREND ORDER BLOCK ENGINE ---
    tr = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    tr = np.insert(tr, 0, h[0] - l[0])
    atr = pd.Series(tr).rolling(14, min_periods=1).mean().values
    hl2 = (h + l) / 2
    up_band = hl2 - 2.0 * atr
    dn_band = hl2 + 2.0 * atr
    trend = 1
    trail_up = up_band[0]
    trail_dn = dn_band[0]

    for i in range(1, n):
        trail_up = max(up_band[i], trail_up) if c[i-1] > trail_up else up_band[i]
        trail_dn = min(dn_band[i], trail_dn) if c[i-1] < trail_dn else dn_band[i]
        if trend == 1 and c[i] < trail_up:
            trend = -1
        elif trend == -1 and c[i] > trail_dn:
            trend = 1

    # Buy/Sell volume ratio trong 10 phiên gần nhất (Order block volume split)
    recent_buy_v = np.sum(v[-10:][c[-10:] >= o[-10:]])
    recent_tot_v = np.sum(v[-10:])
    buy_vol_pct = (recent_buy_v / recent_tot_v * 100) if recent_tot_v > 0 else 50.0

    # --- 2. CHỈ BÁO CHARTPRIME HIGH VOLUME BOXES TRÊN KHUNG NGÀY (1D) ---
    cp_d = _calc_chartprime_sr_boxes(o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0)

    # --- 3. TÍNH TOÁN DỮ LIỆU NẾN TUẦN (1W) & HỘP XANH CHARTPRIME TRÊN KHUNG TUẦN ---
    t = bars.get('t', [])
    cp_w = None
    df_d = None
    df_w = None
    curr_w_c = c[-1]
    curr_w_o = o[-1]
    w_buy_pct = 50.0
    prev_w_buy_pct = 50.0

    if t and len(t) == n and n >= 35:
        try:
            df_d = pd.DataFrame({'c': c, 'h': h, 'l': l, 'o': o, 'v': v, 't': pd.to_datetime(t, unit='s')}).set_index('t')
            df_d['buy_v'] = np.where(df_d['c'] >= df_d['o'], df_d['v'], 0.0)
            df_d['sell_v'] = np.where(df_d['c'] < df_d['o'], df_d['v'], 0.0)
            df_w = df_d.resample('W-FRI').agg({
                'o': 'first', 'h': 'max', 'l': 'min', 'c': 'last', 'v': 'sum',
                'buy_v': 'sum', 'sell_v': 'sum'
            }).dropna(subset=['c'])
            c_w, h_w, l_w, o_w, v_w = df_w['c'].values, df_w['h'].values, df_w['l'].values, df_w['o'].values, df_w['v'].values
            buy_v_w = df_w['buy_v'].values
            n_w = len(c_w)

            if n_w >= 1:
                curr_w_c = float(c_w[-1])
                curr_w_o = float(o_w[-1])
            if n_w >= 205:
                cp_w = _calc_chartprime_sr_boxes(o_w, h_w, l_w, c_w, v_w, lookback=20, vol_len=2, box_width=1.0)

            # Tính khối lượng mua vs bán trong tuần (tính đến hôm nay và đến hết hôm qua)
            dt_last = datetime.fromtimestamp(t[-1])
            start_of_week = dt_last - timedelta(days=dt_last.weekday())
            start_of_week = start_of_week.replace(hour=0, minute=0, second=0, microsecond=0)
            start_of_week_ts = int(start_of_week.timestamp())
            week_indices = [idx for idx, ts in enumerate(t) if ts >= start_of_week_ts]
            if not week_indices:
                week_indices = [n - 1]
            w_buy_v = sum(v[idx] for idx in week_indices if c[idx] >= o[idx])
            w_tot_v = sum(v[idx] for idx in week_indices)
            w_buy_pct = (w_buy_v / w_tot_v * 100) if w_tot_v > 0 else 50.0

            prev_week_indices = [idx for idx in week_indices if idx < n - 1]
            if prev_week_indices:
                prev_w_buy_v = sum(v[idx] for idx in prev_week_indices if c[idx] >= o[idx])
                prev_w_tot_v = sum(v[idx] for idx in prev_week_indices)
                prev_w_buy_pct = (prev_w_buy_v / prev_w_tot_v * 100) if prev_w_tot_v > 0 else 50.0
            elif n_w >= 2 and v_w[-2] > 0:
                prev_w_buy_pct = float(buy_v_w[-2]) / float(v_w[-2]) * 100
        except Exception:
            pass

    curr_c = float(c[-1])
    curr_o = float(o[-1])
    curr_v = float(v[-1])
    avg_v = np.mean(v[-20:]) if len(v) >= 20 else np.mean(v)
    vol_surge = (curr_v / avg_v) if avg_v > 0 else 1.0

    # TH1: ĐIỂM BREAK RES CHUẨN CHARTPRIME (1D)
    if cp_d and cp_d["break_res_now"] and cp_d["break_res_lv"] is not None:
        last_break_res = cp_d["break_res_lv"]
        pct = ((curr_c - last_break_res) / last_break_res) * 100
        desc = f"Break Res {last_break_res:.1f} ({pct:+.1f}%), Vol x{vol_surge:.1f} (Đúng phiên nay)"
        return True, {
            "type": "Break Res",
            "tag": "Break Res",
            "res_level": round(float(last_break_res), 2),
            "pct": round(float(pct), 2),
            "timing": "Đúng phiên nay",
            "trend": "Tăng (Bullish)" if trend == 1 else "Đang hồi phục",
            "buy_vol_pct": round(float(buy_vol_pct), 1),
            "vol_surge": round(float(vol_surge), 2),
            "desc": desc
        }

    is_green_week = (curr_w_c >= curr_w_o)
    is_green_day = (curr_c >= curr_o)
    w_buy_pct_up = (w_buy_pct > prev_w_buy_pct) or (w_buy_pct == 100.0 and prev_w_buy_pct == 100.0 and curr_v > 0)

    # TH2: GẦN ĐÁY HỘP XANH TUẦN (CHUẨN CHARTPRIME 1W)
    if cp_w and cp_w["green_boxes"] and df_d is not None and df_w is not None:
        if is_green_week and is_green_day and (w_buy_pct >= 45.0) and w_buy_pct_up:
            candidates_w = sorted(cp_w["green_boxes"], key=lambda x: abs(curr_w_c - x[0]))
            for w_bot, w_top, w_bar, w_kind in candidates_w:
                pct_from_bot = ((curr_w_c - w_bot) / w_bot) * 100
                if not (0.0 <= pct_from_bot <= 3.5):
                    continue
                week_end = df_w.index[w_bar].normalize()
                week_start = week_end - pd.Timedelta(days=6)
                week_end_excl = week_end + pd.Timedelta(days=1)
                df_d_week = df_d[(df_d.index >= week_start) & (df_d.index < week_end_excl)]
                if not df_d_week.empty:
                    idx_fn = np.argmin if w_kind == "sup" else np.argmax
                    w_box_day_ts = df_d_week.index[int(idx_fn(df_d_week['c'].values))]
                    df_d_box = df_d[df_d.index >= w_box_day_ts]
                    box_buy_v, box_sell_v, box_buy_pct, in_box_cnt = _calc_in_box_volume(
                        df_d_box['o'].values, df_d_box['h'].values, df_d_box['l'].values,
                        df_d_box['c'].values, df_d_box['v'].values, w_bot, w_top
                    )
                else:
                    box_buy_v, box_sell_v, box_buy_pct, in_box_cnt = 0.0, 0.0, 50.0, 0
                if not (in_box_cnt > 0 and box_buy_v > box_sell_v and box_buy_pct > 50.0):
                    continue
                if _is_blocked_by_red_boxes(curr_w_c, w_bot, cp_w["red_boxes"]):
                    continue
                w_date = df_w.index[w_bar].strftime("%d/%m/%Y")
                desc = f"Đáy hộp xanh tuần {w_bot:.1f} (Vùng {w_bot:.1f}–{w_top:.1f}, tạo {w_date}, +{pct_from_bot:.1f}%), Nến tuần & ngày xanh, Buy trong hộp {box_buy_pct:.0f}% > Sell {100-box_buy_pct:.0f}% ({in_box_cnt} phiên, Tuần Mua {prev_w_buy_pct:.0f}% ➔ {w_buy_pct:.0f}%)"
                return True, {
                    "type": "Gần Đáy Hộp Xanh Tuần",
                    "tag": "Gần Đáy Hộp Xanh Tuần",
                    "res_level": round(float(w_bot), 2),
                    "pct": round(float(pct_from_bot), 2),
                    "timing": "Đáy hộp xanh Tuần",
                    "trend": "Tăng (Bullish)" if trend == 1 else "Đang hồi phục",
                    "buy_vol_pct": round(float(w_buy_pct), 1),
                    "vol_surge": round(float(vol_surge), 2),
                    "desc": desc
                }

    # TH3: GẦN ĐÁY HỘP XANH NGÀY (CHUẨN CHARTPRIME 1D)
    if cp_d and cp_d["green_boxes"]:
        if is_green_week and is_green_day and (w_buy_pct >= 45.0):
            candidates_d = sorted(cp_d["green_boxes"], key=lambda x: abs(curr_c - x[0]))
            for d_bot, d_top, d_bar, _d_kind in candidates_d:
                pct_from_d_bot = ((curr_c - d_bot) / d_bot) * 100
                if not (0.0 <= pct_from_d_bot <= 3.5):
                    continue
                d_box_buy_v, d_box_sell_v, d_box_buy_pct, d_in_box_cnt = _calc_in_box_volume(
                    o[d_bar:], h[d_bar:], l[d_bar:], c[d_bar:], v[d_bar:], d_bot, d_top
                )
                if not (d_in_box_cnt > 0 and d_box_buy_v > d_box_sell_v and d_box_buy_pct > 50.0):
                    continue
                if _is_blocked_by_red_boxes(curr_c, d_bot, cp_d["red_boxes"]):
                    continue
                if cp_w and _is_blocked_by_red_boxes(curr_w_c, d_bot, cp_w["red_boxes"]):
                    continue
                d_date = datetime.fromtimestamp(t[d_bar]).strftime("%d/%m/%Y") if (t and d_bar < len(t)) else ""
                d_date_str = f", tạo {d_date}" if d_date else ""
                desc = f"Đáy hộp xanh ngày {d_bot:.1f} (Vùng {d_bot:.1f}–{d_top:.1f}{d_date_str}, +{pct_from_d_bot:.1f}%), Nến tuần & ngày xanh, Buy trong hộp {d_box_buy_pct:.0f}% > Sell {100-d_box_buy_pct:.0f}% ({d_in_box_cnt} phiên, Tuần Mua {w_buy_pct:.0f}%)"
                return True, {
                    "type": "Gần Đáy Hộp Xanh Ngày",
                    "tag": "Gần Đáy Hộp Xanh Ngày",
                    "res_level": round(float(d_bot), 2),
                    "pct": round(float(pct_from_d_bot), 2),
                    "timing": "Đáy hộp xanh Ngày",
                    "trend": "Tăng (Bullish)" if trend == 1 else "Đang hồi phục",
                    "buy_vol_pct": round(float(d_box_buy_pct), 1),
                    "vol_surge": round(float(vol_surge), 2),
                    "desc": desc
                }

    return False, {}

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

    def _fetch_one(sym):
        url = f"https://dchart-api.vndirect.com.vn/dchart/history?symbol={sym}&resolution=D&from={from_t}&to={now}"
        try:
            r = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=7)
            d = r.json()
            if d.get("s") == "ok" and len(d.get("c", [])) >= 25:
                return sym, d
        except Exception:
            pass
        return sym, None

    bars_map = {}
    with ThreadPoolExecutor(max_workers=25) as executor:
        for sym, d in executor.map(_fetch_one, symbols):
            if d:
                bars_map[sym] = d
    return bars_map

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
        "columns": [
            "name",                     # 0: Mã cổ phiếu
            "description",              # 1: Tên doanh nghiệp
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
        ],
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
                and _is_month_buy_candle(it["d"][24], it["d"][25], it["d"][26], it["d"][27])
            ]
            daily_bars_map = fetch_daily_bars_parallel(active_symbols)

            records = []
            for item in items:
                d = item.get("d", [])
                if len(d) < 28:
                    continue

                sym = d[0]
                desc = d[1]
                close = d[2]
                change = round(d[3], 2) if d[3] is not None else 0.0
                vol = int(d[4]) if d[4] is not None else 0

                o_m, c_m, chg_m, rec_m = d[24], d[25], d[26], d[27]

                # 0. ĐIỀU KIỆN CHUNG: NẾN THÁNG PHẢI LÀ NẾN MUA (Nến xanh / Tăng điểm)
                if not _is_month_buy_candle(o_m, c_m, chg_m, rec_m):
                    continue  # Bỏ qua ngay lập tức nếu nến tháng không phải nến mua

                month_candle_desc = f"🟢 Mua ({chg_m:+.1f}%)" if chg_m is not None else "🟢 Mua"

                m_d, s_d, h_d = d[5], d[6], d[7]
                m_d1, s_d1, h_d1 = d[8], d[9], d[10]
                m_d2, s_d2, h_d2 = d[11], d[12], d[13]

                m_w, s_w, h_w = d[14], d[15], d[16]
                m_w1, s_w1, h_w1 = d[17], d[18], d[19]

                rsi = round(d[20], 2) if d[20] is not None else 0.0

                # 1. ĐIỀU KIỆN 1 (ĐK CŨ): Tuần MACD cắt lên Signal
                cond_old = False
                if m_w is not None and s_w is not None and m_w1 is not None and s_w1 is not None:
                    if m_w1 <= s_w1 and m_w > s_w:
                        cond_old = True

                # 2. ĐIỀU KIỆN 2 (ĐK MỚI): MACD Tuần & Ngày động lượng tăng
                cond_new = False
                day_detail = ""
                if (m_w is not None and m_w1 is not None and s_w is not None and h_w is not None and h_w1 is not None):
                    week_green_up = (m_w > m_w1)
                    week_above_cam = (m_w > s_w)
                    week_hist_change = ((h_w1 <= 0 and h_w > 0) or (h_w > h_w1))

                    if week_green_up and week_above_cam and week_hist_change:
                        if (m_d is not None and m_d1 is not None and s_d is not None and 
                            h_d is not None and h_d1 is not None and h_d2 is not None):
                            c_d = get_hist_color_4c(h_d, h_d1)
                            c_d1 = get_hist_color_4c(h_d1, h_d2)
                            day_hist_change = (c_d != c_d1 and c_d in ["Đỏ nhạt", "Xanh đậm"])
                            day_green_up = (m_d > m_d1)

                            if day_hist_change and day_green_up:
                                cond_new = True
                                if m_d <= s_d:
                                    day_detail = f"{c_d1} ➔ {c_d} (Dưới cam)"
                                else:
                                    day_detail = f"{c_d1} ➔ {c_d} (Trên cam)"

                # 3. ĐIỀU KIỆN 3: Volume-Trend OB & SR: Break Res HOẶC Retest
                cond_sr_ob = False
                sr_ob_type = ""
                sr_ob_detail = ""
                bars = daily_bars_map.get(sym)
                if bars:
                    is_match, info = check_condition_3_break_or_retest(bars)
                    if is_match:
                        cond_sr_ob = True
                        sr_ob_type = info.get("type", "")
                        sr_ob_detail = info.get("desc", "")

                # Phân loại nhãn và khóa lọc
                if cond_old and cond_new and cond_sr_ob:
                    filter_cond_badge = f"🌟 Cả 3 ĐK ({sr_ob_type})"
                    filter_cond_key = "all_3"
                    cond_rank = 1
                elif cond_new and cond_sr_ob:
                    filter_cond_badge = f"🔥 ĐK mới + {sr_ob_type}"
                    filter_cond_key = "new_sr"
                    cond_rank = 2
                elif cond_old and cond_sr_ob:
                    filter_cond_badge = f"⚡ ĐK cũ + {sr_ob_type}"
                    filter_cond_key = "old_sr"
                    cond_rank = 3
                elif cond_old and cond_new:
                    filter_cond_badge = "🟢 Cả 2 ĐK cũ/mới"
                    filter_cond_key = "old_new"
                    cond_rank = 4
                elif cond_sr_ob:
                    filter_cond_badge = f"🟣 ĐK 3 ({sr_ob_type})"
                    filter_cond_key = "sr_only"
                    cond_rank = 5
                elif cond_new:
                    filter_cond_badge = "🔵 ĐK mới"
                    filter_cond_key = "new"
                    cond_rank = 6
                elif cond_old:
                    filter_cond_badge = "🟠 ĐK cũ"
                    filter_cond_key = "old"
                    cond_rank = 7
                else:
                    continue  # Bỏ qua nếu không đạt điều kiện nào

                # Xếp hạng tổng thể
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

                # Đánh giá MA / Dao động
                rec_ma = rating_to_text(d[22])
                rec_osc = rating_to_text(d[23])
                ma_osc_str = f"MA: {rec_ma}, Dao động: {rec_osc}"

                tv_url = f"https://vn.tradingview.com/chart/xKsA49eB/?symbol=HOSE:{sym}"
                
                records.append({
                    "Mã CP": sym,
                    "ĐK Lọc": filter_cond_badge,
                    "Nến Tháng": month_candle_desc,
                    "cond_key": filter_cond_key,
                    "cond_rank": cond_rank,
                    "is_sr": cond_sr_ob,
                    "sr_type": sr_ob_type,
                    "is_new": cond_new,
                    "is_old": cond_old,
                    "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)": sr_ob_detail if sr_ob_detail else "Chưa xuất hiện",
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
                    "Chi tiết Ngày": day_detail if day_detail else "Tuần cắt lên",
                    "RSI": rsi,
                    "Tên Doanh Nghiệp": desc
                })
            if records:
                try:
                    cache_str = json.dumps(records, ensure_ascii=False, indent=2)
                    with open("screener_cache.json", "w", encoding="utf-8") as f:
                        f.write(cache_str)
                except Exception:
                    pass
                return pd.DataFrame(records)
    except Exception as e:
        pass

    # Tự động nạp dữ liệu cache dự phòng nếu kết nối mạng từ server đám mây bị nghẽn
    try:
        import os
        if os.path.exists("screener_cache.json"):
            return pd.read_json("screener_cache.json")
    except Exception:
        pass

    return pd.DataFrame()

# Khởi tạo Session
session, auth_status = get_tv_session()

# Sidebar điều khiển
with st.sidebar:
    st.markdown("## 📊 **TradingView**")
    st.markdown("### ⚙️ Cấu Hình Bộ Lọc")
    st.markdown(f"**Tài khoản:** `{auth_status}`")
    st.markdown(f"**Bố cục biểu đồ:** `Volume-Trend OB & SR Breaks`")
    
    st.markdown("---")
    
    cond_filter_opt = st.selectbox(
        "🎯 Lọc theo điều kiện:",
        [
            "Tất cả", 
            "Chỉ ĐK 3 (Break Res HOẶC Đáy Hộp Xanh)",
            "Chỉ Điểm Break Res (ĐK 3)",
            "Chỉ Đáy Hộp Xanh (Tuần & Ngày)",
            "Chỉ Đáy Hộp Xanh Tuần (1W)",
            "Chỉ Đáy Hộp Xanh Ngày (1D)",
            "Chỉ ĐK mới (Tuần MACD > Cam, Ngày hướng lên)", 
            "Chỉ ĐK cũ (Tuần MACD cắt lên Cam)", 
            "Đạt từ 2 ĐK trở lên (Kết hợp)",
            "Chỉ Cả 3 ĐK (Siêu hội tụ)"
        ],
        index=0
    )

    auto_refresh = st.checkbox("🔄 Tự động cập nhật (Realtime)", value=False)
    refresh_rate = st.selectbox("Tần suất làm mới", [15, 30, 60, 120], index=1, format_func=lambda x: f"{x} giây")
    
    min_vol = st.number_input("Khối lượng tối thiểu (CP):", min_value=0, value=0, step=5000)
    search_sym = st.text_input("🔍 Tìm nhanh mã CP:").upper().strip()
    
    if st.button("🚀 Quét Lại Ngay", use_container_width=True):
        st.cache_data.clear()
        st.rerun()

# Tiêu đề giao diện
st.markdown('<div class="main-header">📈 BỘ LỌC CỔ PHIẾU REALTIME - TRADINGVIEW</div>', unsafe_allow_html=True)
st.markdown(f"""
<div class="sub-header">
    • <b>[ĐIỀU KIỆN CHUNG]:</b> 100% Nến Tháng (1M) phải là <b>Nến Mua (Nến xanh / Tăng điểm)</b>.<br>
    • <b>[ĐK 1 (Cũ)]:</b> Tuần (1W) MACD Xanh cắt lên Signal Cam.<br>
    • <b>[ĐK 2 (Mới)]:</b> Tuần (1W) MACD Xanh hướng lên & nằm trên Signal Cam, Histogram đổi màu | Ngày (1D) Histogram đổi màu, MACD Xanh hướng lên Signal Cam.<br>
    • <b>[ĐK 3 (MỚI)]:</b> Kết hợp <b>Volume-Trend Order Block Engine</b> & <b>SR Breaks and Resets</b> (Tìm cổ phiếu đang ở điểm <b>Break Res</b> hoặc <b>Gần Đáy Hộp Xanh Đã Hình Thành (1W/1D)</b>, Nến tuần &amp; ngày xanh, khối lượng <b>Buy nằm trong hộp xanh &gt; 50%</b>).<br>
    • Cập nhật: <b>{datetime.now().strftime("%H:%M:%S - %d/%m/%Y")}</b>
</div>
""", unsafe_allow_html=True)

# Lấy dữ liệu
df_stocks = fetch_screener_data()

if df_stocks.empty:
    st.warning("⚠️ Hiện tại không lấy được danh sách hoặc không có mã nào thỏa mãn điều kiện.")
else:
    # Lọc theo bộ chọn điều kiện sidebar
    if "Chỉ ĐK 3" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_sr"] == True]
    elif "Chỉ Điểm Break Res" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Break Res")]
    elif "Chỉ Đáy Hộp Xanh (Tuần & Ngày)" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"].str.contains("Gần Đáy Hộp Xanh"))]
    elif "Chỉ Đáy Hộp Xanh Tuần" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Gần Đáy Hộp Xanh Tuần")]
    elif "Chỉ Đáy Hộp Xanh Ngày" in cond_filter_opt:
        df_stocks = df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Gần Đáy Hộp Xanh Ngày")]
    elif "Chỉ ĐK mới" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_new"] == True]
    elif "Chỉ ĐK cũ" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["is_old"] == True]
    elif "Đạt từ 2 ĐK" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["cond_key"].isin(["all_3", "new_sr", "old_sr", "old_new"])]
    elif "Chỉ Cả 3 ĐK" in cond_filter_opt:
        df_stocks = df_stocks[df_stocks["cond_key"] == "all_3"]

    # Lọc theo thanh khoản và tìm kiếm
    if min_vol > 0:
        df_stocks = df_stocks[df_stocks["Khối lượng"] >= min_vol]
    if search_sym:
        df_stocks = df_stocks[df_stocks["Mã CP"].str.contains(search_sym)]

    # SẮP XẾP CỔ PHIẾU THEO THỨ TỰ:
    # 1. Thứ hạng điều kiện lọc (1 -> 7)
    # 2. Xếp hạng kỹ thuật: Mua mạnh -> Mua -> Trung tính -> Bán -> Bán mạnh
    # 3. RSI giảm dần
    rank_map = {
        "🟢 Mua mạnh": 1,
        "🟢 Mua": 2,
        "🟡 Trung tính": 3,
        "🔴 Bán": 4,
        "🔴 Bán mạnh": 5
    }
    df_stocks["_rank"] = df_stocks["Xếp hạng kỹ thuật"].map(lambda x: rank_map.get(x, 99))
    df_stocks = df_stocks.sort_values(by=["cond_rank", "_rank", "RSI"], ascending=[True, True, False]).reset_index(drop=True)

    # Thống kê nhanh Metrics
    col1, col2, col3, col4, col5 = st.columns(5)
    with col1:
        st.metric("Tổng Số Cổ Phiếu Đạt", f"{len(df_stocks)} mã")
    with col2:
        br_count = len(df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"] == "Break Res")])
        st.metric("🚀 Break Res (ĐK 3)", f"{br_count} mã")
    with col3:
        box_count = len(df_stocks[(df_stocks["is_sr"] == True) & (df_stocks["sr_type"].str.contains("Gần Đáy Hộp Xanh"))])
        st.metric("🟢 Đáy Hộp Xanh (1W/1D)", f"{box_count} mã")
    with col4:
        new_count = len(df_stocks[df_stocks["is_new"] == True])
        st.metric("🔵 ĐK Mới", f"{new_count} mã")
    with col5:
        old_count = len(df_stocks[df_stocks["is_old"] == True])
        st.metric("🟠 ĐK Cũ", f"{old_count} mã")

    st.markdown("---")

    # Thứ tự các cột hiển thị trong bảng
    col_order = [
        "Mã CP",
        "ĐK Lọc",
        "Nến Tháng",
        "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)",
        "Xếp hạng kỹ thuật",
        "Đánh giá MA / Dao động",
        "Xem Biểu đồ TV",
        "Giá (đ)",
        "Thay đổi (%)",
        "Khối lượng",
        "MACD (1W)",
        "Signal (1W)",
        "Histogram (1W)",
        "MACD (1D)",
        "Signal (1D)",
        "Chi tiết Ngày",
        "RSI",
        "Tên Doanh Nghiệp"
    ]

    st.dataframe(
        df_stocks,
        column_order=col_order,
        column_config={
            "Mã CP": st.column_config.TextColumn("Mã CP", width=75),
            "ĐK Lọc": st.column_config.TextColumn("ĐK Lọc", width=160),
            "Nến Tháng": st.column_config.TextColumn("Nến Tháng", width=110),
            "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)": st.column_config.TextColumn("Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)", width=245),
            "Xếp hạng kỹ thuật": st.column_config.TextColumn("Xếp hạng kỹ thuật", width=125),
            "Đánh giá MA / Dao động": st.column_config.TextColumn("Đánh giá MA / Dao động", width=190),
            "Xem Biểu đồ TV": st.column_config.LinkColumn("TradingView", display_text="📊 Mở TV", width=95),
            "Giá (đ)": st.column_config.NumberColumn("Giá (đ)", format="%d đ", width=90),
            "Thay đổi (%)": st.column_config.NumberColumn("Thay đổi (%)", format="%.2f %%", width=95),
            "Khối lượng": st.column_config.NumberColumn("Khối lượng", format="%d CP", width=105),
            "MACD (1W)": st.column_config.NumberColumn("MACD (1W)", format="%.2f", width=90),
            "Signal (1W)": st.column_config.NumberColumn("Signal (1W)", format="%.2f", width=90),
            "Histogram (1W)": st.column_config.NumberColumn("Histogram (1W)", format="%.2f", width=95),
            "MACD (1D)": st.column_config.NumberColumn("MACD (1D)", format="%.2f", width=90),
            "Signal (1D)": st.column_config.NumberColumn("Signal (1D)", format="%.2f", width=90),
            "Chi tiết Ngày": st.column_config.TextColumn("Chi tiết Ngày", width=180),
            "RSI": st.column_config.NumberColumn("RSI", format="%.2f", width=80),
            "Tên Doanh Nghiệp": st.column_config.TextColumn("Tên Doanh Nghiệp", width=220)
        },
        use_container_width=True,
        hide_index=True
    )

    # Nút mở nhanh biểu đồ dạng grid
    st.markdown("### 🎯 Phím Tắt Mở Trực Tiếp Trên TradingView:")
    ticker_cols = st.columns(8)
    for idx, row in df_stocks.iterrows():
        col_idx = idx % 8
        with ticker_cols[col_idx]:
            sym = row["Mã CP"]
            url = row["Xem Biểu đồ TV"]
            st.link_button(f"📊 {sym}", url, use_container_width=True)

# Tự động refresh nếu được bật
if auto_refresh:
    time.sleep(refresh_rate)
    st.rerun()
