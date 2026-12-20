"""
CHƯƠNG TRÌNH LỌC CỔ PHIẾU REALTIME TRỰC TIẾP TỪ TRADINGVIEW & DỮ LIỆU THỊ TRƯỜNG
Tài khoản: quanvcb@gmail.com
Tiêu chí lọc:
* ĐIỀU KIỆN CHUNG (Áp dụng cho ĐK 1–5): Nến Tháng (1M) bắt buộc phải là NẾN MUA (Nến xanh / Tăng điểm).
  (Riêng ĐK 6 & ĐK 7 được phép nhận diện sớm ngay cả khi Nến Tháng chưa xanh, đặc biệt các mã tạo đáy đảo chiều sớm).
1. ĐIỀU KIỆN 1 (ĐK CŨ):
   - Đồ thị Tuần (1W): Đường xanh (MACD) cắt lên đường cam (Signal).
2. ĐIỀU KIỆN 2 (ĐK MỚI):
   - Đồ thị Tuần (1W): MACD xanh hướng lên và nằm trên Signal cam, Histogram đổi màu.
   - Đồ thị Ngày (1D): Histogram đổi màu, MACD xanh hướng lên Signal cam.
3. ĐIỀU KIỆN 3 (MỚI THÊM):
   - Kết hợp 2 chỉ báo: Volume- Trend Order Block Engine & SR Breaks and Resets.
   - Điều kiện: Cổ phiếu theo Ngày (1D) đang ở điểm BREAK RES hoặc GẦN ĐÁY HỘP XANH CÓ XU HƯỚNG ĐI LÊN,
     xu hướng thuận từ Trend Engine / Order Block và khối lượng xác nhận.
4. ĐIỀU KIỆN 4 (SẮP BREAK RES - CẢNH BÁO SỚM):
   - Chưa Break Res ở phiên hiện tại nhưng đang tích lũy trong Hộp Đỏ kháng cự ChartPrime (1D)
     hoặc cách mép trên Hộp Đỏ (res_lv1) <= 3.0%.
   - Đồng thuận tăng: Nến Tuần & Ngày xanh, MACD > Signal trên cả khung Tuần (1W) & Ngày (1D),
     tỷ lệ Mua tuần >= 55%, Mua 5 phiên gần nhất >= 60%, và khối lượng TB 5 phiên >= 0.85x TB 20 phiên.
5. ĐIỀU KIỆN 5 (SẮP BÙNG NỔ):
   - Giữ các điều kiện của Gần Đáy Hộp Xanh (1W/1D: Nến Tuần & Ngày xanh, Mua tuần >= 45%,
     tổng Buy hộp > 50%, không bị Hộp Đỏ chặn sát phía trên), NHƯNG không giới hạn mức tăng giá
     so với đáy Hộp Xanh (>= 0%, bỏ trần +3.5%).
   - Khối lượng giao dịch trong ngày phải lớn hơn 2 lần bình quân 10 phiên liền trước (Vol > 2x TB10).
6. ĐIỀU KIỆN 6 (NHẬN DIỆN NGÀY ĐẦU SÓNG TĂNG > 8% / 3 PHIÊN — HÌNH THÁI 1 BỨT PHÁ XU HƯỚNG):
   - Nến Ngày & Tuần xanh, khối lượng giao dịch lớn hơn ngày liền trước (Vol > phiên trước),
     đóng cửa top 30% biên độ phiên, tăng >= 2.5%, phá đỉnh đóng cửa 5 phiên,
     Close > SMA20, MACD(1D) > Signal và Histogram 1D tăng.
7. ĐIỀU KIỆN 7 (ĐK 3 / ĐK 6 GẦN ĐÁY HỘP HIỆN TẠI 1D):
   - Chỉ xét đối với các ngày/cổ phiếu thỏa Điều kiện 6 hoặc Điều kiện 3,
     đồng thời có Hộp ChartPrime 1D hiện tại (Xanh hoặc Đỏ):
     giá thấp nhất (Low) của ngày hiện tại (T) phải là mức thấp nhất kể từ sau ngày tạo đáy hộp
     (Low[T] <= min(Low[min_bar+1..T-1]), tức chưa có phiên nào sau đáy hộp có Low thấp hơn Low[T]),
     và sắp xếp theo độ chênh lệch với đáy hộp từ gần nhất đến xa nhất.
"""

import sys
import time
import requests
import pandas as pd
import numpy as np
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from concurrent.futures import ThreadPoolExecutor

VN_TZ = timezone(timedelta(hours=7))

def _get_tz(tz_name=None):
    """Lấy đối tượng múi giờ theo tên IANA, mặc định UTC+7."""
    if not tz_name:
        return VN_TZ
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return VN_TZ

def rating_to_text(val):
    if val is None:
        return "N/A"
    if val >= 0.5:
        return "MUA MẠNH"
    elif val > 0.1:
        return "MUA"
    elif val <= -0.5:
        return "BÁN MẠNH"
    elif val < -0.1:
        return "BÁN"
    else:
        return "TRUNG TÍNH"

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

def _build_cp_snapshot(break_res_now, break_res_lv, sup_bar, sup_lv, sup_lv1, sup_is_green, res_bar, res_lv, res_lv1, res_is_green):
    green_boxes = []
    red_boxes = []
    if sup_bar is not None and not np.isnan(sup_lv1):
        box_entry = (float(sup_lv1), float(sup_lv), int(sup_bar), "sup")
        (green_boxes if sup_is_green else red_boxes).append(box_entry)
    if res_bar is not None and not np.isnan(res_lv):
        box_entry = (float(res_lv), float(res_lv1), int(res_bar), "res_flip")
        (green_boxes if res_is_green else red_boxes).append(box_entry)
    return {
        "break_res_now": bool(break_res_now),
        "break_res_lv": float(break_res_lv) if not np.isnan(break_res_lv) else None,
        "green_boxes": green_boxes,
        "red_boxes": red_boxes,
    }

def _calc_chartprime_sr_boxes(o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0, record_indices=None):
    """
    Tái lập chính xác 100% chỉ báo:
    'Support and Resistance (High Volume Boxes) [ChartPrime]' trên TradingView.
    Nếu truyền record_indices (set các chỉ số bar), trả về dict {idx: snapshot} chỉ trong 1 lượt duyệt.
    """
    n = len(c)
    if n < 205:
        return {} if record_indices is not None else None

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
    prev_c = np.nan
    prev_sup_lv = np.nan
    prev_sup_lv1 = np.nan
    prev_res_lv = np.nan
    prev_res_lv1 = np.nan
    last_break_res = False
    last_break_res_lv = np.nan

    snapshots = {} if record_indices is not None else None
    max_rec_idx = max(record_indices) if (record_indices and len(record_indices) > 0) else -1
    if record_indices is not None and max_rec_idx < 0:
        return snapshots

    loop_end = min(n, max_rec_idx + 1) if record_indices is not None else n

    for i in range(loop_end):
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

        brekout_res = (not np.isnan(res_lv1) and not np.isnan(prev_res_lv1) and c[i] > res_lv1 and prev_c <= prev_res_lv1)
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

        if record_indices is not None:
            if i in record_indices and i >= 204:
                snapshots[i] = _build_cp_snapshot(
                    bool(brekout_res and not prev_res_is_sup),
                    res_lv1,
                    sup_bar, sup_lv, sup_lv1, sup_is_green,
                    res_bar, res_lv, res_lv1, res_is_green,
                )
        elif i == n - 1:
            last_break_res = bool(brekout_res and not prev_res_is_sup)
            last_break_res_lv = res_lv1

        prev_l = l[i]
        prev_h = h[i]
        prev_c = c[i]
        prev_sup_lv = sup_lv
        prev_sup_lv1 = sup_lv1
        prev_res_lv = res_lv
        prev_res_lv1 = res_lv1

    if record_indices is not None:
        return snapshots

    return _build_cp_snapshot(
        last_break_res,
        last_break_res_lv,
        sup_bar, sup_lv, sup_lv1, sup_is_green,
        res_bar, res_lv, res_lv1, res_is_green,
    )

def _calc_box_volume(o_arr, c_arr, v_arr):
    """Tính tổng khối lượng Buy (nến tăng thực sự c > o) vs tổng khối lượng từ ngày tạo hộp."""
    cnt = len(v_arr)
    if cnt == 0:
        return 0.0, 0.0, 0.0, 0.0, 0
    buy_v = float(np.sum(v_arr[c_arr > o_arr]))
    sell_v = float(np.sum(v_arr[c_arr < o_arr]))
    tot_v = float(np.sum(v_arr))
    buy_pct = (buy_v / tot_v * 100.0) if tot_v > 0 else 0.0
    sell_pct = (sell_v / tot_v * 100.0) if tot_v > 0 else 0.0
    return buy_v, sell_v, buy_pct, sell_pct, cnt

def _is_blocked_by_red_boxes(price, box_bot, red_boxes, check_closer_to_red=True):
    """Kiểm tra giá có đang nằm quá sát phía dưới Hộp Đỏ kháng cự không."""
    for red_bot, _red_top, _bar, _kind in red_boxes:
        if red_bot > price:
            if check_closer_to_red and abs(price - red_bot) <= abs(price - box_bot):
                return True
            if (red_bot - price) / red_bot * 100 <= 3.0:
                return True
    return False

def _calc_ema_macd(close_series):
    """Tính MACD (12, 26, 9) từ chuỗi giá đóng cửa."""
    s = pd.Series(close_series, dtype=float)
    ema12 = s.ewm(span=12, adjust=False).mean()
    ema26 = s.ewm(span=26, adjust=False).mean()
    macd = ema12 - ema26
    signal = macd.ewm(span=9, adjust=False).mean()
    hist = macd - signal
    return macd.values, signal.values, hist.values

def _calc_weekly_stats(o, h, l, c, v, t):
    """Tổng hợp nến Tuần (1W) và tỷ lệ khối lượng Mua trong tuần từ dữ liệu Ngày."""
    n = len(c)
    curr_w_c = float(c[-1])
    curr_w_o = float(o[-1])
    w_buy_pct = 50.0
    prev_w_buy_pct = 50.0
    df_d = None
    df_w = None

    if t is not None and len(t) == n and n >= 35:
        try:
            idx_dt = pd.to_datetime(t, unit='s', utc=True).tz_convert(VN_TZ).tz_localize(None)
            df_d = pd.DataFrame({'c': c, 'h': h, 'l': l, 'o': o, 'v': v}, index=idx_dt)
            df_d['buy_v'] = np.where(df_d['c'] > df_d['o'], df_d['v'], 0.0)
            df_d['sell_v'] = np.where(df_d['c'] < df_d['o'], df_d['v'], 0.0)
            df_w = df_d.resample('W-FRI').agg({
                'o': 'first', 'h': 'max', 'l': 'min', 'c': 'last', 'v': 'sum',
                'buy_v': 'sum', 'sell_v': 'sum'
            }).dropna(subset=['c'])
            if len(df_w) >= 1:
                curr_w_c = float(df_w['c'].iloc[-1])
                curr_w_o = float(df_w['o'].iloc[-1])

            dt_last = datetime.fromtimestamp(int(t[-1]), tz=VN_TZ)
            start_of_week = (dt_last - timedelta(days=dt_last.weekday())).replace(hour=0, minute=0, second=0, microsecond=0)
            start_of_week_ts = int(start_of_week.timestamp())
            week_indices = [idx for idx, ts in enumerate(t) if ts >= start_of_week_ts]
            if not week_indices:
                week_indices = [n - 1]
            w_buy_v = sum(v[idx] for idx in week_indices if c[idx] > o[idx])
            w_tot_v = sum(v[idx] for idx in week_indices)
            w_buy_pct = (w_buy_v / w_tot_v * 100.0) if w_tot_v > 0 else 50.0

            prev_week_indices = [idx for idx in week_indices if idx < n - 1]
            if prev_week_indices:
                prev_w_buy_v = sum(v[idx] for idx in prev_week_indices if c[idx] > o[idx])
                prev_w_tot_v = sum(v[idx] for idx in prev_week_indices)
                prev_w_buy_pct = (prev_w_buy_v / prev_w_tot_v * 100.0) if prev_w_tot_v > 0 else 50.0
            elif len(df_w) >= 2 and df_w['v'].iloc[-2] > 0:
                prev_w_buy_pct = float(df_w['buy_v'].iloc[-2]) / float(df_w['v'].iloc[-2]) * 100.0
        except Exception:
            pass

    return {
        "df_d": df_d,
        "df_w": df_w,
        "curr_w_c": curr_w_c,
        "curr_w_o": curr_w_o,
        "w_buy_pct": w_buy_pct,
        "prev_w_buy_pct": prev_w_buy_pct,
    }

def _get_cp_weekly(df_w):
    """Tính Hộp ChartPrime trên khung Tuần (1W) nếu đủ số nến."""
    if df_w is not None and len(df_w) >= 205:
        return _calc_chartprime_sr_boxes(
            df_w['o'].values, df_w['h'].values, df_w['l'].values, df_w['c'].values, df_w['v'].values,
            lookback=20, vol_len=2, box_width=1.0
        )
    return None

def _daily_bars_to_df(daily_bars, tz_obj):
    """Chuyển dữ liệu nến Ngày dict sang DataFrame chuẩn theo múi giờ phiên giao dịch."""
    if not daily_bars or "c" not in daily_bars or not daily_bars.get("t"):
        return None
    t_d = np.asarray(daily_bars["t"], dtype=np.int64)
    o_d = np.asarray(daily_bars["o"], dtype=float)
    h_d = np.asarray(daily_bars["h"], dtype=float)
    l_d = np.asarray(daily_bars["l"], dtype=float)
    c_d = np.asarray(daily_bars["c"], dtype=float)
    v_d = np.asarray(daily_bars["v"], dtype=float)
    dates_d = [datetime.fromtimestamp(int(ts), tz=tz_obj).date() for ts in t_d]
    idx_d = pd.to_datetime(dates_d)
    df_d = pd.DataFrame({'o': o_d, 'h': h_d, 'l': l_d, 'c': c_d, 'v': v_d}, index=idx_d)
    df_d = df_d[~df_d.index.duplicated(keep='last')].sort_index()
    df_d['buy_v'] = np.where(df_d['c'] > df_d['o'], df_d['v'], 0.0)
    df_d['sell_v'] = np.where(df_d['c'] < df_d['o'], df_d['v'], 0.0)
    return df_d

def _calc_daily_stats_from_hourly(o, h, l, c, v, t, daily_bars=None, session_tz=None):
    """Tổng hợp nến Ngày (1D) và tỷ lệ khối lượng Mua trong ngày từ dữ liệu 1 Giờ (1H)."""
    n = len(c)
    curr_d_c = float(c[-1])
    curr_d_o = float(o[-1])
    d_buy_pct = 50.0
    prev_d_buy_pct = 50.0
    df_h = None
    df_d = None
    tz_obj = _get_tz(session_tz) if not hasattr(session_tz, "utcoffset") else session_tz
    h_session_dates = []
    df_d_dates = []

    if t is not None and len(t) == n and n >= 1:
        try:
            idx_dt = pd.to_datetime(t, unit='s', utc=True).tz_convert(VN_TZ).tz_localize(None)
            df_h = pd.DataFrame({'o': o, 'h': h, 'l': l, 'c': c, 'v': v}, index=idx_dt)
            df_h['buy_v'] = np.where(df_h['c'] > df_h['o'], df_h['v'], 0.0)
            df_h['sell_v'] = np.where(df_h['c'] < df_h['o'], df_h['v'], 0.0)

            h_session_dates = [datetime.fromtimestamp(int(ts), tz=tz_obj).date() for ts in t]
            curr_session_date = h_session_dates[-1]
            day_indices = [idx for idx, d_val in enumerate(h_session_dates) if d_val == curr_session_date]
            if not day_indices:
                day_indices = [n - 1]

            curr_d_o = float(o[day_indices[0]])
            curr_d_h = float(np.max(h[day_indices]))
            curr_d_l = float(np.min(l[day_indices]))
            curr_d_c = float(c[-1])
            curr_d_v = float(np.sum(v[day_indices]))
            d_buy_v = float(sum(v[idx] for idx in day_indices if c[idx] > o[idx]))
            d_sell_v = float(sum(v[idx] for idx in day_indices if c[idx] < o[idx]))
            d_buy_pct = (d_buy_v / curr_d_v * 100.0) if curr_d_v > 0 else 50.0

            if isinstance(daily_bars, pd.DataFrame):
                df_d_full = daily_bars
            elif isinstance(daily_bars, dict):
                df_d_full = _daily_bars_to_df(daily_bars, tz_obj)
            else:
                df_d_full = None

            df_h_sess = df_h.copy()
            df_h_sess.index = pd.to_datetime(h_session_dates)
            df_h_daily = df_h_sess.groupby(level=0).agg({
                'o': 'first', 'h': 'max', 'l': 'min', 'c': 'last', 'v': 'sum',
                'buy_v': 'sum', 'sell_v': 'sum',
            }).dropna(subset=['c'])

            if df_d_full is not None and not df_d_full.empty and not df_h_daily.empty:
                first_h_ts = df_h_daily.index.min()
                if len(df_h_daily) >= 2:
                    df_d_hist = df_d_full[df_d_full.index <= first_h_ts]
                    df_h_after = df_h_daily[df_h_daily.index > first_h_ts]
                    df_d = pd.concat([df_d_hist, df_h_after])
                else:
                    curr_session_ts = pd.Timestamp(curr_session_date)
                    df_d_hist = df_d_full[df_d_full.index < curr_session_ts]
                    df_d = pd.concat([df_d_hist, df_h_daily])
            else:
                df_d = df_h_daily
            df_d_dates = [ts.date() for ts in df_d.index]

            prev_day_indices = [idx for idx in day_indices if idx < n - 1]
            if prev_day_indices:
                prev_d_buy_v = sum(v[idx] for idx in prev_day_indices if c[idx] > o[idx])
                prev_d_tot_v = sum(v[idx] for idx in prev_day_indices)
                prev_d_buy_pct = (prev_d_buy_v / prev_d_tot_v * 100.0) if prev_d_tot_v > 0 else 50.0
            elif len(df_d) >= 2 and df_d['v'].iloc[-2] > 0:
                prev_d_buy_pct = float(df_d['buy_v'].iloc[-2]) / float(df_d['v'].iloc[-2]) * 100.0
        except Exception:
            pass

    return {
        "df_h": df_h,
        "df_d": df_d,
        "curr_d_c": curr_d_c,
        "curr_d_o": curr_d_o,
        "d_buy_pct": d_buy_pct,
        "prev_d_buy_pct": prev_d_buy_pct,
        "h_session_dates": h_session_dates,
        "df_d_dates": df_d_dates,
        "session_tz": tz_obj,
    }

def _unpack_mtf_stats(stats, base_tf="1D"):
    """Chuẩn hóa bộ thống kê đa khung (1W/1D cho 1D mode, 1D/1H cho 1H mode)."""
    if base_tf == "1H":
        return (
            stats.get("df_h"),
            stats.get("df_d"),
            stats["curr_d_c"],
            stats["curr_d_o"],
            stats["d_buy_pct"],
            stats["prev_d_buy_pct"],
        )
    return (
        stats.get("df_d"),
        stats.get("df_w"),
        stats["curr_w_c"],
        stats["curr_w_o"],
        stats["w_buy_pct"],
        stats["prev_w_buy_pct"],
    )

def _match_green_box_signal(
    o, c, v, t, cp_base, cp_mtf, mtf_stats,
    max_pct_from_bot=3.5,
    check_closer_to_red=True,
    check_weekly_red_for_daily=True,
    base_tf="1D",
):
    """
    Tìm tín hiệu Hộp Xanh (khung trên ưu tiên trước, sau đó khung chính):
    - base_tf='1D': khung trên 1W, khung chính 1D.
    - base_tf='1H': khung trên 1D, khung chính 1H.
    """
    curr_c = float(c[-1])
    curr_o = float(o[-1])
    curr_v = float(v[-1])
    df_base, df_mtf, curr_mtf_c, curr_mtf_o, mtf_buy_pct, prev_mtf_buy_pct = _unpack_mtf_stats(mtf_stats, base_tf)

    is_green_mtf = (curr_mtf_c > curr_mtf_o)
    is_green_base = (curr_c > curr_o)
    if not (is_green_mtf and is_green_base and mtf_buy_pct >= 45.0):
        return None

    mtf_buy_pct_up = (mtf_buy_pct > prev_mtf_buy_pct) or (mtf_buy_pct == 100.0 and prev_mtf_buy_pct == 100.0 and curr_v > 0)
    mtf_tf_label = "Ngày" if base_tf == "1H" else "Tuần"
    base_tf_label = "1H" if base_tf == "1H" else "Ngày"

    # Ưu tiên Hộp Xanh khung trên (1W cho 1D mode, 1D cho 1H mode)
    if cp_mtf and cp_mtf["green_boxes"] and df_base is not None and df_mtf is not None and mtf_buy_pct_up:
        candidates_m = sorted(cp_mtf["green_boxes"], key=lambda x: abs(curr_mtf_c - x[0]))
        for m_bot, m_top, m_bar, m_kind in candidates_m:
            pct_from_bot = ((curr_mtf_c - m_bot) / m_bot) * 100
            if pct_from_bot < 0.0 or (max_pct_from_bot is not None and pct_from_bot > max_pct_from_bot):
                continue
            if base_tf == "1H":
                df_d_dates = mtf_stats.get("df_d_dates") or []
                h_sess_dates = mtf_stats.get("h_session_dates") or []
                box_start_date = df_d_dates[m_bar] if m_bar < len(df_d_dates) else df_mtf.index[m_bar].date()
                first_h_date = h_sess_dates[0] if h_sess_dates else box_start_date
                h_start_idx = next((idx for idx, d_val in enumerate(h_sess_dates) if d_val >= box_start_date), None)
                if h_start_idx is not None:
                    box_buy_v, box_sell_v, box_buy_pct, box_sell_pct, box_bar_cnt = _calc_box_volume(
                        o[h_start_idx:], c[h_start_idx:], v[h_start_idx:]
                    )
                    if box_start_date < first_h_date and df_d_dates:
                        pre_mask = [(d_val >= box_start_date and d_val < first_h_date) for d_val in df_d_dates]
                        if any(pre_mask):
                            df_pre = df_mtf[pre_mask]
                            pre_buy = float(df_pre['buy_v'].sum())
                            pre_sell = float(df_pre['sell_v'].sum())
                            pre_tot = float(df_pre['v'].sum())
                            h_buy = float(np.sum(v[h_start_idx:][c[h_start_idx:] > o[h_start_idx:]]))
                            h_sell = float(np.sum(v[h_start_idx:][c[h_start_idx:] < o[h_start_idx:]]))
                            h_tot = float(np.sum(v[h_start_idx:]))
                            box_buy_v = pre_buy + h_buy
                            box_sell_v = pre_sell + h_sell
                            tot_all = pre_tot + h_tot
                            box_buy_pct = (box_buy_v / tot_all * 100.0) if tot_all > 0 else 0.0
                            box_sell_pct = (box_sell_v / tot_all * 100.0) if tot_all > 0 else 0.0
                else:
                    box_buy_v, box_sell_v, box_buy_pct, box_sell_pct, box_bar_cnt = 0.0, 0.0, 0.0, 0.0, 0
            else:
                week_end = df_mtf.index[m_bar].normalize()
                week_start = week_end - pd.Timedelta(days=6)
                week_end_excl = week_end + pd.Timedelta(days=1)
                df_d_week = df_base[(df_base.index >= week_start) & (df_base.index < week_end_excl)]
                if not df_d_week.empty:
                    idx_fn = np.argmin if m_kind == "sup" else np.argmax
                    w_box_day_ts = df_d_week.index[int(idx_fn(df_d_week['c'].values))]
                    df_d_box = df_base[df_base.index >= w_box_day_ts]
                    box_buy_v, box_sell_v, box_buy_pct, box_sell_pct, box_bar_cnt = _calc_box_volume(
                        df_d_box['o'].values, df_d_box['c'].values, df_d_box['v'].values
                    )
                else:
                    box_buy_v, box_sell_v, box_buy_pct, box_sell_pct, box_bar_cnt = 0.0, 0.0, 0.0, 0.0, 0

            if not (box_bar_cnt > 0 and box_buy_v > box_sell_v and box_buy_pct > 50.0):
                continue
            if _is_blocked_by_red_boxes(curr_mtf_c, m_bot, cp_mtf["red_boxes"], check_closer_to_red=check_closer_to_red):
                continue
            m_date = df_mtf.index[m_bar].strftime("%d/%m/%Y")
            return {
                "timeframe": mtf_tf_label,
                "bot": float(m_bot),
                "top": float(m_top),
                "pct": float(pct_from_bot),
                "date_str": m_date,
                "box_buy_pct": float(box_buy_pct),
                "box_sell_pct": float(box_sell_pct),
                "box_bar_cnt": int(box_bar_cnt),
                "w_buy_pct": float(mtf_buy_pct),
                "prev_w_buy_pct": float(prev_mtf_buy_pct),
            }

    # Hộp Xanh khung chính (1D cho 1D mode, 1H cho 1H mode)
    if cp_base and cp_base["green_boxes"]:
        candidates_b = sorted(cp_base["green_boxes"], key=lambda x: abs(curr_c - x[0]))
        date_fmt = "%d/%m %H:%M" if base_tf == "1H" else "%d/%m/%Y"
        for b_bot, b_top, b_bar, _b_kind in candidates_b:
            pct_from_b_bot = ((curr_c - b_bot) / b_bot) * 100
            if pct_from_b_bot < 0.0 or (max_pct_from_bot is not None and pct_from_b_bot > max_pct_from_bot):
                continue
            b_box_buy_v, b_box_sell_v, b_box_buy_pct, b_box_sell_pct, b_box_cnt = _calc_box_volume(
                o[b_bar:], c[b_bar:], v[b_bar:]
            )
            if not (b_box_cnt > 0 and b_box_buy_v > b_box_sell_v and b_box_buy_pct > 50.0):
                continue
            if _is_blocked_by_red_boxes(curr_c, b_bot, cp_base["red_boxes"], check_closer_to_red=check_closer_to_red):
                continue
            if check_weekly_red_for_daily and cp_mtf and _is_blocked_by_red_boxes(curr_mtf_c, b_bot, cp_mtf["red_boxes"], check_closer_to_red=check_closer_to_red):
                continue
            b_date = datetime.fromtimestamp(int(t[b_bar]), tz=VN_TZ).strftime(date_fmt) if (t is not None and b_bar < len(t)) else ""
            return {
                "timeframe": base_tf_label,
                "bot": float(b_bot),
                "top": float(b_top),
                "pct": float(pct_from_b_bot),
                "date_str": b_date,
                "box_buy_pct": float(b_box_buy_pct),
                "box_sell_pct": float(b_box_sell_pct),
                "box_bar_cnt": int(b_box_cnt),
                "w_buy_pct": float(mtf_buy_pct),
                "prev_w_buy_pct": float(prev_mtf_buy_pct),
            }

    return None

def check_condition_3_break_or_retest(
    bars,
    timing_label="Đúng phiên nay",
    precomputed_cp_d=None,
    precomputed_w_stats=None,
    precomputed_cp_w=None,
    base_tf="1D",
    daily_bars=None,
    session_tz=None,
):
    """
    Kiểm tra ĐIỀU KIỆN 3: Kết hợp Volume-Trend Order Block Engine &
    Support and Resistance (High Volume Boxes) [ChartPrime]:
    - base_tf='1D': Break Res (1D), Gần Đáy Hộp Xanh Tuần (1W) hoặc Ngày (1D).
    - base_tf='1H': Break Res (1H), Gần Đáy Hộp Xanh Ngày (1D) hoặc Giờ (1H).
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

    # Buy/Sell volume ratio trong 10 nến gần nhất
    recent_buy_v = np.sum(v[-10:][c[-10:] >= o[-10:]])
    recent_tot_v = np.sum(v[-10:])
    buy_vol_pct = (recent_buy_v / recent_tot_v * 100) if recent_tot_v > 0 else 50.0

    # --- 2. CHARTPRIME BOXES KHUNG CHÍNH (1D hoặc 1H) & KHUNG TRÊN (1W hoặc 1D) ---
    cp_base = precomputed_cp_d if precomputed_cp_d is not None else _calc_chartprime_sr_boxes(o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0)

    t = bars.get('t', [])
    if base_tf == "1H":
        mtf_stats = precomputed_w_stats if precomputed_w_stats is not None else _calc_daily_stats_from_hourly(
            o, h, l, c, v, t, daily_bars=daily_bars, session_tz=session_tz or bars.get("tz")
        )
        cp_mtf = precomputed_cp_w if precomputed_cp_w is not None else _get_cp_weekly(mtf_stats["df_d"])
    else:
        mtf_stats = precomputed_w_stats if precomputed_w_stats is not None else _calc_weekly_stats(o, h, l, c, v, t)
        cp_mtf = precomputed_cp_w if precomputed_cp_w is not None else _get_cp_weekly(mtf_stats["df_w"])

    curr_c = float(c[-1])
    curr_v = float(v[-1])
    avg_v = np.mean(v[-20:]) if len(v) >= 20 else np.mean(v)
    vol_surge = (curr_v / avg_v) if avg_v > 0 else 1.0

    # TH1: ĐIỂM BREAK RES CHUẨN CHARTPRIME (khung chính)
    if cp_base and cp_base["break_res_now"] and cp_base["break_res_lv"] is not None:
        last_break_res = cp_base["break_res_lv"]
        pct = ((curr_c - last_break_res) / last_break_res) * 100
        desc = f"Break Res {last_break_res:.1f} ({pct:+.1f}%), Vol x{vol_surge:.1f} ({timing_label})"
        return True, {
            "type": "Break Res",
            "tag": "Break Res",
            "res_level": round(float(last_break_res), 2),
            "pct": round(float(pct), 2),
            "timing": timing_label,
            "trend": "Tăng (Bullish)" if trend == 1 else "Đang hồi phục",
            "buy_vol_pct": round(float(buy_vol_pct), 1),
            "vol_surge": round(float(vol_surge), 2),
            "desc": desc
        }

    # TH2 & TH3: GẦN ĐÁY HỘP XANH (khung trên / khung chính, 0% - 3.5%)
    match = _match_green_box_signal(o, c, v, t, cp_base, cp_mtf, mtf_stats, max_pct_from_bot=3.5, base_tf=base_tf)
    if match:
        tf = match["timeframe"]
        bot = match["bot"]
        top = match["top"]
        pct = match["pct"]
        bar_unit = "nến 1H" if base_tf == "1H" else "phiên"
        candle_lbl = "Nến ngày & 1H xanh" if base_tf == "1H" else "Nến tuần & ngày xanh"
        mtf_buy_lbl = "Ngày Mua" if base_tf == "1H" else "Tuần Mua"
        is_higher_box = (tf == ("Ngày" if base_tf == "1H" else "Tuần"))
        if is_higher_box:
            desc = (
                f"Đáy hộp xanh {tf.lower()} {bot:.1f} (Vùng {bot:.1f}–{top:.1f}, tạo {match['date_str']}, +{pct:.1f}%), "
                f"{candle_lbl}, Buy hộp {match['box_buy_pct']:.0f}% > Sell {match['box_sell_pct']:.0f}% "
                f"({match['box_bar_cnt']} {bar_unit}, {mtf_buy_lbl} {match['prev_w_buy_pct']:.0f}% ➔ {match['w_buy_pct']:.0f}%)"
            )
            sig_type = f"Gần Đáy Hộp Xanh {tf}"
            return True, {
                "type": sig_type,
                "tag": sig_type,
                "res_level": round(bot, 2),
                "pct": round(pct, 2),
                "timing": f"Đáy hộp xanh {tf}",
                "trend": "Tăng (Bullish)" if trend == 1 else "Đang hồi phục",
                "buy_vol_pct": round(match["w_buy_pct"], 1),
                "vol_surge": round(float(vol_surge), 2),
                "desc": desc
            }
        else:
            b_date_str = f", tạo {match['date_str']}" if match["date_str"] else ""
            tf_lbl = "1H" if base_tf == "1H" else "ngày"
            desc = (
                f"Đáy hộp xanh {tf_lbl} {bot:.1f} (Vùng {bot:.1f}–{top:.1f}{b_date_str}, +{pct:.1f}%), "
                f"{candle_lbl}, Buy hộp {match['box_buy_pct']:.0f}% > Sell {match['box_sell_pct']:.0f}% "
                f"({match['box_bar_cnt']} {bar_unit}, {mtf_buy_lbl} {match['w_buy_pct']:.0f}%)"
            )
            sig_type = f"Gần Đáy Hộp Xanh {tf}"
            return True, {
                "type": sig_type,
                "tag": sig_type,
                "res_level": round(bot, 2),
                "pct": round(pct, 2),
                "timing": f"Đáy hộp xanh {tf}",
                "trend": "Tăng (Bullish)" if trend == 1 else "Đang hồi phục",
                "buy_vol_pct": round(match["box_buy_pct"], 1),
                "vol_surge": round(float(vol_surge), 2),
                "desc": desc
            }

    return False, {}

def check_condition_4_near_break_res(
    bars,
    m_w=None,
    s_w=None,
    m_d=None,
    s_d=None,
    precomputed_cp_d=None,
    precomputed_w_stats=None,
    base_tf="1D",
    daily_bars=None,
    session_tz=None,
):
    """
    Kiểm tra ĐIỀU KIỆN 4 (SẮP BREAK RES - CẢNH BÁO SỚM):
    - base_tf='1D': trên khung 1D & 1W.
    - base_tf='1H': trên khung 1H & 1D tương ứng.
    """
    if not bars or 'c' not in bars:
        return False, {}

    c = np.array(bars['c'], dtype=float)
    h = np.array(bars['h'], dtype=float)
    l = np.array(bars['l'], dtype=float)
    o = np.array(bars['o'], dtype=float)
    v = np.array(bars['v'], dtype=float)
    n = len(c)
    if n < 205:
        return False, {}

    cp_base = precomputed_cp_d if precomputed_cp_d is not None else _calc_chartprime_sr_boxes(o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0)
    if not cp_base or cp_base["break_res_now"] or not cp_base["red_boxes"]:
        return False, {}

    curr_c = float(c[-1])
    curr_o = float(o[-1])
    prev_c = float(c[-2])
    curr_v = float(v[-1])

    target_box = None
    for rb_bot, rb_top, rb_bar, rb_kind in cp_base["red_boxes"]:
        if rb_kind != "res_flip" or curr_c > rb_top:
            continue
        dist_top_pct = (rb_top - curr_c) / curr_c * 100.0
        inside_box = (curr_c >= rb_bot)
        if inside_box or dist_top_pct <= 3.0:
            if target_box is None or dist_top_pct < target_box["dist_top_pct"]:
                target_box = {
                    "res_bot": float(rb_bot),
                    "res_top": float(rb_top),
                    "rb_bar": int(rb_bar),
                    "dist_top_pct": float(dist_top_pct),
                    "inside_box": inside_box,
                }
    if target_box is None:
        return False, {}

    t = bars.get('t', [])
    if base_tf == "1H":
        mtf_stats = precomputed_w_stats if precomputed_w_stats is not None else _calc_daily_stats_from_hourly(
            o, h, l, c, v, t, daily_bars=daily_bars, session_tz=session_tz or bars.get("tz")
        )
    else:
        mtf_stats = precomputed_w_stats if precomputed_w_stats is not None else _calc_weekly_stats(o, h, l, c, v, t)
    _, df_mtf, curr_mtf_c, curr_mtf_o, mtf_buy_pct, _ = _unpack_mtf_stats(mtf_stats, base_tf)
    is_green_mtf = (curr_mtf_c > curr_mtf_o)
    is_green_base = (curr_c > curr_o) or (curr_c == curr_o and curr_c >= prev_c)
    if not (is_green_mtf and is_green_base):
        return False, {}

    if m_d is None or s_d is None:
        md_arr, sd_arr, _ = _calc_ema_macd(c)
        m_b_val, s_b_val = float(md_arr[-1]), float(sd_arr[-1])
    else:
        m_b_val, s_b_val = float(m_d), float(s_d)

    if m_w is None or s_w is None:
        if df_mtf is None or len(df_mtf) < 5:
            return False, {}
        mw_arr, sw_arr, _ = _calc_ema_macd(df_mtf['c'].values)
        m_m_val, s_m_val = float(mw_arr[-1]), float(sw_arr[-1])
    else:
        m_m_val, s_m_val = float(m_w), float(s_w)

    if not (m_b_val > s_b_val and m_m_val > s_m_val):
        return False, {}

    tot_v5 = float(np.sum(v[-5:]))
    buy_v5 = float(np.sum(v[-5:][c[-5:] > o[-5:]]))
    buy5_pct = (buy_v5 / tot_v5 * 100.0) if tot_v5 > 0 else 0.0

    avg_v20 = float(np.mean(v[-20:])) if n >= 20 else float(np.mean(v))
    avg_v5 = float(np.mean(v[-5:]))
    vol_x20 = (curr_v / avg_v20) if avg_v20 > 0 else 0.0
    vol5_x20 = (avg_v5 / avg_v20) if avg_v20 > 0 else 0.0

    if not (mtf_buy_pct >= 55.0 and buy5_pct >= 60.0 and vol5_x20 >= 0.85):
        return False, {}

    zone_label = "Trong Hộp Đỏ" if target_box["inside_box"] else "Sát Hộp Đỏ"
    res_bot = target_box["res_bot"]
    res_top = target_box["res_top"]
    dist_top = target_box["dist_top_pct"]
    candle_lbl = "Ngày & 1H xanh" if base_tf == "1H" else "Tuần & Ngày xanh"
    mtf_lbl = "Ngày" if base_tf == "1H" else "Tuần"
    desc = (
        f"{zone_label} {res_bot:.1f}–{res_top:.1f} (Còn -{dist_top:.1f}% vượt Res), "
        f"{candle_lbl}, Mua5 {buy5_pct:.0f}% / {mtf_lbl} {mtf_buy_pct:.0f}%, Vol5 x{vol5_x20:.1f}"
    )
    return True, {
        "type": "Sắp Break Res",
        "zone": zone_label,
        "res_bot": round(res_bot, 2),
        "res_top": round(res_top, 2),
        "dist_top_pct": round(dist_top, 2),
        "inside_box": target_box["inside_box"],
        "w_buy_pct": round(float(mtf_buy_pct), 1),
        "buy5_pct": round(float(buy5_pct), 1),
        "vol_x20": round(float(vol_x20), 2),
        "vol5_x20": round(float(vol5_x20), 2),
        "desc": desc,
    }

def check_condition_5_explosive(
    bars,
    precomputed_cp_d=None,
    precomputed_w_stats=None,
    precomputed_cp_w=None,
    base_tf="1D",
    daily_bars=None,
    session_tz=None,
):
    """
    Kiểm tra ĐIỀU KIỆN 5 (SẮP BÙNG NỔ):
    - base_tf='1D': trên khung 1W/1D và Vol(1D) > 2x TB10(1D).
    - base_tf='1H': trên khung 1D/1H và Vol(1H) > 2x TB10(1H).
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

    curr_v = float(v[-1])
    avg_v10_prev = float(np.mean(v[-11:-1]))
    if avg_v10_prev <= 0 or curr_v <= 2.0 * avg_v10_prev:
        return False, {}

    vol_x10 = curr_v / avg_v10_prev
    cp_base = precomputed_cp_d if precomputed_cp_d is not None else _calc_chartprime_sr_boxes(o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0)
    t = bars.get('t', [])
    if base_tf == "1H":
        mtf_stats = precomputed_w_stats if precomputed_w_stats is not None else _calc_daily_stats_from_hourly(
            o, h, l, c, v, t, daily_bars=daily_bars, session_tz=session_tz or bars.get("tz")
        )
        cp_mtf = precomputed_cp_w if precomputed_cp_w is not None else _get_cp_weekly(mtf_stats["df_d"])
    else:
        mtf_stats = precomputed_w_stats if precomputed_w_stats is not None else _calc_weekly_stats(o, h, l, c, v, t)
        cp_mtf = precomputed_cp_w if precomputed_cp_w is not None else _get_cp_weekly(mtf_stats["df_w"])

    match = _match_green_box_signal(
        o, c, v, t, cp_base, cp_mtf, mtf_stats,
        max_pct_from_bot=None,
        check_closer_to_red=False,
        check_weekly_red_for_daily=False,
        base_tf=base_tf,
    )
    if not match:
        return False, {}

    tf = match["timeframe"]
    bot = match["bot"]
    top = match["top"]
    pct = match["pct"]
    bar_unit = "nến 1H" if base_tf == "1H" else "phiên"
    candle_lbl = "Nến ngày & 1H xanh" if base_tf == "1H" else "Nến tuần & ngày xanh"
    mtf_buy_lbl = "Ngày Mua" if base_tf == "1H" else "Tuần Mua"
    is_higher_box = (tf == ("Ngày" if base_tf == "1H" else "Tuần"))
    if is_higher_box:
        desc = (
            f"Hộp xanh {tf.lower()} {bot:.1f}–{top:.1f} (tạo {match['date_str']}, +{pct:.1f}%), "
            f"Vol x{vol_x10:.1f} TB10, {candle_lbl}, Buy hộp {match['box_buy_pct']:.0f}% > Sell {match['box_sell_pct']:.0f}% "
            f"({match['box_bar_cnt']} {bar_unit}, {mtf_buy_lbl} {match['prev_w_buy_pct']:.0f}% ➔ {match['w_buy_pct']:.0f}%)"
        )
    else:
        b_date_str = f", tạo {match['date_str']}" if match["date_str"] else ""
        tf_lbl = "1H" if base_tf == "1H" else "ngày"
        desc = (
            f"Hộp xanh {tf_lbl} {bot:.1f}–{top:.1f}{b_date_str} (+{pct:.1f}%), "
            f"Vol x{vol_x10:.1f} TB10, {candle_lbl}, Buy hộp {match['box_buy_pct']:.0f}% > Sell {match['box_sell_pct']:.0f}% "
            f"({match['box_bar_cnt']} {bar_unit}, {mtf_buy_lbl} {match['w_buy_pct']:.0f}%)"
        )

    return True, {
        "type": "Sắp Bùng Nổ",
        "timeframe": tf,
        "box_bot": round(bot, 2),
        "box_top": round(top, 2),
        "pct": round(pct, 2),
        "vol_x10": round(float(vol_x10), 2),
        "desc": desc,
    }

def _calc_supertrend(h, l, c, length=10, mult=3.0):
    """Tính hướng Supertrend(length, mult): 1 (Bullish), -1 (Bearish)."""
    n = len(c)
    tr = np.empty(n)
    tr[0] = h[0] - l[0]
    tr[1:] = np.maximum(h[1:] - l[1:], np.maximum(np.abs(h[1:] - c[:-1]), np.abs(l[1:] - c[:-1])))
    atr = _pine_rma(tr, length)
    hl2 = (h + l) / 2.0
    ub = hl2 + mult * atr
    lb = hl2 - mult * atr
    st_dir = np.ones(n, dtype=int)
    final_ub = ub.copy()
    final_lb = lb.copy()
    for i in range(1, n):
        if np.isnan(atr[i]):
            continue
        final_lb[i] = lb[i] if (np.isnan(final_lb[i - 1]) or lb[i] > final_lb[i - 1] or c[i - 1] < final_lb[i - 1]) else final_lb[i - 1]
        final_ub[i] = ub[i] if (np.isnan(final_ub[i - 1]) or ub[i] < final_ub[i - 1] or c[i - 1] > final_ub[i - 1]) else final_ub[i - 1]
        if st_dir[i - 1] == 1:
            st_dir[i] = -1 if c[i] < final_lb[i] else 1
        else:
            st_dir[i] = 1 if c[i] > final_ub[i] else -1
    return st_dir

def _is_current_week_green(o, c, t):
    """Kiểm tra nhanh Nến Tuần (1W) hiện tại có đang xanh (Close > Open tuần) không."""
    n = len(c)
    if n == 0:
        return False
    if t is None or len(t) != n:
        return bool(c[-1] > o[-1])
    last_dt = datetime.fromtimestamp(int(t[-1]), tz=VN_TZ)
    last_wk = last_dt.isocalendar()[:2]
    first_w = n - 1
    while first_w > 0:
        prev_wk = datetime.fromtimestamp(int(t[first_w - 1]), tz=VN_TZ).isocalendar()[:2]
        if prev_wk != last_wk:
            break
        first_w -= 1
    return bool(float(c[-1]) > float(o[first_w]))

def _is_current_day_green_from_hourly(o, c, t, session_tz=None):
    """Kiểm tra nhanh Nến Ngày (1D) hiện tại có đang xanh từ chuỗi 1H không."""
    n = len(c)
    if n == 0:
        return False
    if t is None or len(t) != n:
        return bool(c[-1] > o[-1])
    tz_obj = _get_tz(session_tz) if not hasattr(session_tz, "utcoffset") else session_tz
    last_day = datetime.fromtimestamp(int(t[-1]), tz=tz_obj).date()
    first_d = n - 1
    while first_d > 0:
        prev_day = datetime.fromtimestamp(int(t[first_d - 1]), tz=tz_obj).date()
        if prev_day != last_day:
            break
        first_d -= 1
    return bool(float(c[-1]) > float(o[first_d]))

def check_condition_6_early_quality(
    bars,
    precomputed_hd=None,
    precomputed_rsi=None,
    precomputed_md=None,
    precomputed_sd=None,
    precomputed_w_stats=None,
    base_tf="1D",
    min_ret_pct=None,
    session_tz=None,
):
    """
    Kiểm tra ĐIỀU KIỆN 6 (NHẬN DIỆN NẾN ĐẦU SÓNG — HÌNH THÁI 1 BỨT PHÁ XU HƯỚNG):
    - base_tf='1D': Nến Ngày & Tuần xanh, Vol > ngày trước, tăng >= 2.5%, top 30%, vượt đỉnh 5P, > SMA20, MACD(1D)>Sig, Hist(1D) tăng.
    - base_tf='1H': Nến 1H & Ngày xanh, Vol > nến 1H trước, tăng >= 0.5%, top 30%, vượt đỉnh 5 nến 1H, > SMA20(1H), MACD(1H)>Sig, Hist(1H) tăng.
    """
    if not bars or 'c' not in bars:
        return False, {}

    c = np.asarray(bars['c'], dtype=float)
    h = np.asarray(bars['h'], dtype=float)
    l = np.asarray(bars['l'], dtype=float)
    o = np.asarray(bars['o'], dtype=float)
    v = np.asarray(bars['v'], dtype=float)
    n = len(c)
    if n < 35 or c[-2] <= 0:
        return False, {}

    if not (c[-1] > o[-1]):
        return False, {}

    prev_v = float(v[-2])
    curr_v = float(v[-1])
    if prev_v <= 0 or curr_v <= prev_v:
        return False, {}
    vol_x_prev = curr_v / prev_v

    ret_threshold = min_ret_pct if min_ret_pct is not None else (0.5 if base_tf == "1H" else 2.5)
    ret_1p = (float(c[-1]) - float(c[-2])) / float(c[-2]) * 100.0
    if ret_1p < ret_threshold:
        return False, {}

    rng = float(h[-1]) - float(l[-1])
    close_pos = ((float(c[-1]) - float(l[-1])) / rng) if rng > 0 else 0.5
    if close_pos < 0.70:
        return False, {}

    hi5_prev = float(np.max(c[-6:-1]))
    if float(c[-1]) <= hi5_prev:
        return False, {}

    if precomputed_w_stats is not None:
        _, _, curr_mtf_c, curr_mtf_o, _, _ = _unpack_mtf_stats(precomputed_w_stats, base_tf)
        mtf_green = bool(curr_mtf_c > curr_mtf_o)
    elif base_tf == "1H":
        mtf_green = _is_current_day_green_from_hourly(o, c, bars.get('t'), session_tz=session_tz or bars.get("tz"))
    else:
        mtf_green = _is_current_week_green(o, c, bars.get('t'))
    if not mtf_green:
        return False, {}

    c_vnd = c * 1000.0
    sma20 = float(np.mean(c_vnd[-20:]))
    if float(c_vnd[-1]) <= sma20:
        return False, {}

    if (
        precomputed_md is not None and len(precomputed_md) == n
        and precomputed_sd is not None and len(precomputed_sd) == n
        and precomputed_hd is not None and len(precomputed_hd) == n
    ):
        md_arr, sd_arr, hd_arr = precomputed_md, precomputed_sd, precomputed_hd
    else:
        md_arr, sd_arr, hd_arr = _calc_ema_macd(c_vnd)

    if float(hd_arr[-1]) <= float(hd_arr[-2]) or float(md_arr[-1]) <= float(sd_arr[-1]):
        return False, {}

    if base_tf == "1H":
        desc = f"HT1 Bứt phá: +{ret_1p:.2f}% | Vol x{vol_x_prev:.1f} nến 1H trước | Vượt đỉnh 5 nến, >SMA20, Ngày xanh, MACD>Sig"
    else:
        desc = f"HT1 Bứt phá: +{ret_1p:.1f}% | Vol x{vol_x_prev:.1f} phiên trước | Vượt đỉnh 5P, >SMA20, Tuần xanh, MACD>Sig"
    return True, {
        "type": "6A Bứt phá xu hướng",
        "is_6a": True,
        "is_6b": False,
        "vol_x_prev": round(vol_x_prev, 2),
        "ret_1d": round(ret_1p, 2),
        "desc": desc,
    }

def check_condition_7_box_bottom_dk6(
    bars,
    precomputed_cp_d=None,
    precomputed_cond6=None,
    precomputed_cond3=None,
    precomputed_hd=None,
    precomputed_rsi=None,
    precomputed_md=None,
    precomputed_sd=None,
    precomputed_w_stats=None,
    precomputed_cp_w=None,
    base_tf="1D",
    daily_bars=None,
    session_tz=None,
):
    """
    Kiểm tra ĐIỀU KIỆN 7 (ĐK 3 / ĐK 6 GẦN GIÁ THẤP NHẤT HỘP HIỆN TẠI):
    - Chỉ so giá thấp nhất đối với các nến/mã thỏa Điều kiện 6 hoặc Điều kiện 3.
    - Xét trên các hộp ChartPrime khung chính (1D hoặc 1H) đang hiện hữu (cả Hộp Xanh và Hộp Đỏ).
    """
    if not bars or 'c' not in bars:
        return False, {}

    o = np.asarray(bars['o'], dtype=float)
    h = np.asarray(bars['h'], dtype=float)
    l = np.asarray(bars['l'], dtype=float)
    c = np.asarray(bars['c'], dtype=float)
    v = np.asarray(bars['v'], dtype=float)
    n = len(c)
    if n < 205:
        return False, {}

    if precomputed_cond6 is not None:
        is_dk6, dk6_info = precomputed_cond6
    else:
        is_dk6, dk6_info = check_condition_6_early_quality(
            bars,
            precomputed_hd=precomputed_hd,
            precomputed_rsi=precomputed_rsi,
            precomputed_md=precomputed_md,
            precomputed_sd=precomputed_sd,
            precomputed_w_stats=precomputed_w_stats,
            base_tf=base_tf,
            session_tz=session_tz,
        )

    cp_base = precomputed_cp_d
    if precomputed_cond3 is not None:
        is_dk3, dk3_info = precomputed_cond3
    else:
        if cp_base is None:
            cp_base = _calc_chartprime_sr_boxes(
                o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0
            )
        is_dk3, dk3_info = check_condition_3_break_or_retest(
            bars,
            precomputed_cp_d=cp_base,
            precomputed_w_stats=precomputed_w_stats,
            precomputed_cp_w=precomputed_cp_w,
            base_tf=base_tf,
            daily_bars=daily_bars,
            session_tz=session_tz,
        )

    if not is_dk6 and not is_dk3:
        return False, {}

    if cp_base is None:
        cp_base = _calc_chartprime_sr_boxes(
            o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0
        )
    if not cp_base:
        return False, {}

    l_curr = float(l[-1])
    t = bars.get('t', [])
    src_parts = []
    if is_dk6:
        src_parts.append((dk6_info or {}).get("type") or "ĐK 6")
    if is_dk3:
        dk3_type = (dk3_info or {}).get("type") or ""
        src_parts.append(f"ĐK 3: {dk3_type}" if dk3_type else "ĐK 3")
    src_type = " + ".join(src_parts) if src_parts else "ĐK 3/6"

    best_match = None
    for color_prio, (box_color, box_list) in enumerate((
        ("Hộp Xanh", cp_base.get("green_boxes", [])),
        ("Hộp Đỏ", cp_base.get("red_boxes", [])),
    )):
        for bot, top, bx_bar, kind in box_list:
            if bx_bar is None or bx_bar < 0 or bx_bar >= n or bot <= 0:
                continue
            l_slice = l[bx_bar:]
            min_idx_rel = int(np.argmin(l_slice))
            min_bar = int(bx_bar) + min_idx_rel
            min_l_box = float(l[min_bar])
            if min_l_box <= 0:
                continue
            if min_bar < n - 2:
                min_after = float(np.min(l[min_bar + 1 : n - 1]))
                if l_curr > min_after + 1e-9:
                    continue
            dist_min_pct = abs(l_curr - min_l_box) / min_l_box * 100.0
            sort_key = (round(dist_min_pct, 9), color_prio, -int(bx_bar))
            if best_match is None or sort_key < best_match["sort_key"]:
                best_match = {
                    "sort_key": sort_key,
                    "box_color": box_color,
                    "bot": float(bot),
                    "top": float(top),
                    "bx_bar": int(bx_bar),
                    "kind": kind,
                    "min_bar": min_bar,
                    "min_l_box": min_l_box,
                    "dist_min_pct": float(dist_min_pct),
                }

    if best_match is None:
        return False, {}

    box_color = best_match["box_color"]
    bot = best_match["bot"]
    top = best_match["top"]
    bx_bar = best_match["bx_bar"]
    kind = best_match["kind"]
    min_bar = best_match["min_bar"]
    min_l_box = best_match["min_l_box"]
    dist_min_pct = best_match["dist_min_pct"]

    dt_fmt = "%d/%m %H:%M" if base_tf == "1H" else "%d/%m/%Y"
    box_date = ""
    min_date = ""
    if t is not None and len(t) == n:
        if bx_bar < len(t):
            box_date = datetime.fromtimestamp(int(t[bx_bar]), tz=VN_TZ).strftime(dt_fmt)
        if min_bar < len(t):
            min_date = datetime.fromtimestamp(int(t[min_bar]), tz=VN_TZ).strftime(dt_fmt)

    kind_lbl = "Hỗ trợ" if kind == "sup" else "Flip"
    date_part = f", tạo {box_date}" if box_date else ""
    min_date_part = f" ({min_date})" if min_date else ""
    if min_bar == n - 1 or dist_min_pct <= 1e-9:
        diff_lbl = "Chênh +0.00% (trùng đáy hộp)"
    else:
        diff_lbl = f"Chênh +{dist_min_pct:.2f}%"
    tf_lbl = "1H" if base_tf == "1H" else "1D"
    desc = (
        f"{diff_lbl} | {box_color} {tf_lbl} ({kind_lbl}) {bot:.1f}–{top:.1f}{date_part} | "
        f"Low T={l_curr:.2f}, Min hộp={min_l_box:.2f}{min_date_part} | {src_type}"
    )
    return True, {
        "type": f"ĐK 7 ({box_color})",
        "box_color": box_color,
        "box_kind": kind,
        "box_bot": round(bot, 2),
        "box_top": round(top, 2),
        "l_curr": round(l_curr, 2),
        "min_l_box": round(min_l_box, 2),
        "min_bar": min_bar,
        "min_date": min_date,
        "dist_min_pct": round(dist_min_pct, 4),
        "dk6_type": src_type,
        "src_type": src_type,
        "desc": desc,
    }

def classify_filter_conditions(cond_old, cond_new, cond_sr_ob, sr_ob_type, cond_near_break=False, cond_explosive=False, cond_early_rev=False, cond_dk7=False):
    """Phân loại nhãn ĐK Lọc, khóa lọc và thứ hạng ưu tiên thống nhất cho CLI & Web."""
    exp_suffix = " + 💥 Sắp Bùng Nổ" if cond_explosive else ""
    rev_suffix = " + 🎯 ĐK 6" if cond_early_rev else ""
    if cond_dk7:
        rev_suffix = f"{rev_suffix} + 💎 ĐK 7" if rev_suffix else " + 💎 ĐK 7"
    tail = exp_suffix + rev_suffix
    if cond_old and cond_new and cond_sr_ob:
        return f"🌟 Cả 3 ĐK ({sr_ob_type}){tail}", "all_3", 1
    if cond_new and cond_sr_ob:
        return f"🔥 ĐK mới + {sr_ob_type}{tail}", "new_sr", 2
    if cond_old and cond_sr_ob:
        return f"⚡ ĐK cũ + {sr_ob_type}{tail}", "old_sr", 3
    if cond_old and cond_new and cond_near_break:
        return f"🎯 ĐK cũ/mới + Sắp Break Res{tail}", "old_new_near", 4
    if cond_new and cond_near_break:
        return f"🚀 ĐK mới + Sắp Break Res{tail}", "new_near", 5
    if cond_old and cond_near_break:
        return f"🚀 ĐK cũ + Sắp Break Res{tail}", "old_near", 6
    if cond_old and cond_new and cond_explosive:
        return f"💥 ĐK cũ/mới + Sắp Bùng Nổ{rev_suffix}", "old_new_explosive", 7
    if cond_old and cond_new:
        return f"🟢 Cả 2 ĐK cũ/mới{rev_suffix}", "old_new", 8
    if cond_sr_ob and cond_explosive:
        return f"💥 ĐK 3 ({sr_ob_type}) + Sắp Bùng Nổ{rev_suffix}", "sr_explosive", 9
    if cond_sr_ob:
        return f"🟣 ĐK 3 ({sr_ob_type}){rev_suffix}", "sr_only", 10
    if cond_near_break and cond_explosive:
        return f"💥 ĐK 4 + Sắp Bùng Nổ{rev_suffix}", "near_explosive", 11
    if cond_near_break:
        return f"🟡 ĐK 4 (Sắp Break Res){rev_suffix}", "near_only", 12
    if cond_new and cond_explosive:
        return f"💥 ĐK mới + Sắp Bùng Nổ{rev_suffix}", "new_explosive", 13
    if cond_old and cond_explosive:
        return f"💥 ĐK cũ + Sắp Bùng Nổ{rev_suffix}", "old_explosive", 14
    if cond_explosive:
        return f"💥 ĐK 5 (Sắp Bùng Nổ){rev_suffix}", "explosive_only", 15
    if cond_new:
        return f"🔵 ĐK mới{rev_suffix}", "new", 16
    if cond_old:
        return f"🟠 ĐK cũ{rev_suffix}", "old", 17
    if cond_dk7:
        return "💎 ĐK 7 (ĐK 3/6 Đáy hộp)", "dk7_box_bottom", 18
    if cond_early_rev:
        return "🎯 ĐK 6 (Ngày đầu sóng)", "early_rev_only", 19
    return None, "", 99

def evaluate_macd_conditions(m_w, s_w, h_w, m_w1, s_w1, h_w1, m_d, s_d, h_d, m_d1, h_d1, h_d2):
    """Đánh giá ĐK 1 (Cũ) và ĐK 2 (Mới) từ bộ giá trị MACD Tuần (1W) & Ngày (1D)."""
    cond_old = False
    if m_w is not None and s_w is not None and m_w1 is not None and s_w1 is not None:
        if m_w1 <= s_w1 and m_w > s_w:
            cond_old = True

    cond_new = False
    day_detail = ""
    if m_w is not None and m_w1 is not None and s_w is not None and h_w is not None and h_w1 is not None:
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
                    pos_str = "Dưới cam" if m_d <= s_d else "Trên cam"
                    day_detail = f"{c_d1} ➔ {c_d} ({pos_str})"
    return cond_old, cond_new, day_detail

def calc_rsi_series(close_arr, length=14):
    """Tính chuỗi RSI(14) theo công thức Wilder RMA chuẩn TradingView."""
    arr = np.asarray(close_arr, dtype=float)
    n = len(arr)
    out = np.full(n, np.nan)
    if n <= length:
        return out
    diff = np.diff(arr)
    gain = np.where(diff > 0, diff, 0.0)
    loss = np.where(diff < 0, -diff, 0.0)
    avg_g = _pine_rma(gain, length)
    avg_l = _pine_rma(loss, length)
    for i in range(length - 1, len(diff)):
        g, l = avg_g[i], avg_l[i]
        if np.isnan(g) or np.isnan(l):
            continue
        if l == 0:
            out[i + 1] = 100.0 if g > 0 else 50.0
        else:
            out[i + 1] = 100.0 - (100.0 / (1.0 + (g / l)))
    return out

def web_rating_badge(val):
    """Chuyển điểm đánh giá kỹ thuật [-1, 1] sang nhãn badge hiển thị Web."""
    if val is None or np.isnan(val):
        return "🟡 Trung tính"
    if val >= 0.5:
        return "🟢 Mua mạnh"
    if val > 0.1:
        return "🟢 Mua"
    if val <= -0.5:
        return "🔴 Bán mạnh"
    if val < -0.1:
        return "🔴 Bán"
    return "🟡 Trung tính"

def _calc_historical_rating(c_arr, rsi_val, m_d, s_d):
    """Ước lượng xếp hạng kỹ thuật (MA & Dao động) tại một thời điểm lịch sử."""
    s = pd.Series(c_arr, dtype=float)
    curr = float(c_arr[-1])
    ma_votes = []
    for p in (10, 20, 30, 50, 100, 200):
        if len(c_arr) >= p:
            sma = float(s.iloc[-p:].mean())
            ema = float(s.ewm(span=p, adjust=False).mean().iloc[-1])
            ma_votes.append(1.0 if curr > sma else (-1.0 if curr < sma else 0.0))
            ma_votes.append(1.0 if curr > ema else (-1.0 if curr < ema else 0.0))
    ma_score = float(np.mean(ma_votes)) if ma_votes else 0.0

    osc_votes = []
    if not np.isnan(rsi_val):
        if rsi_val >= 70:
            osc_votes.append(-1.0)
        elif rsi_val <= 30:
            osc_votes.append(1.0)
        elif rsi_val > 55:
            osc_votes.append(0.5)
        elif rsi_val < 45:
            osc_votes.append(-0.5)
        else:
            osc_votes.append(0.0)
    osc_votes.append(1.0 if m_d > s_d else (-1.0 if m_d < s_d else 0.0))
    osc_score = float(np.mean(osc_votes)) if osc_votes else 0.0

    total_score = 0.65 * ma_score + 0.35 * osc_score
    rec_badge = web_rating_badge(total_score)

    def _lbl(v):
        if v >= 0.5:
            return "Mua mạnh"
        if v > 0.1:
            return "Mua"
        if v <= -0.5:
            return "Bán mạnh"
        if v < -0.1:
            return "Bán"
        return "Trung tính"

    return rec_badge, f"MA: {_lbl(ma_score)}, Dao động: {_lbl(osc_score)}"

def get_available_trading_dates(bars_map):
    """Lấy danh sách các ngày giao dịch (UTC+7) có mặt trong dữ liệu lịch sử."""
    date_set = set()
    for bars in bars_map.values():
        for ts in bars.get("t", []):
            date_set.add(datetime.fromtimestamp(int(ts), tz=VN_TZ).date())
    return sorted(date_set)

def scan_historical_dates(
    bars_map,
    desc_map,
    target_dates,
    price_scale=1000.0,
    keep_all=False,
    allow_zero_vol=False,
    tv_symbol_map=None,
):
    """
    Quét lại bộ lọc đa điều kiện (ĐK chung + ĐK 1, 2, 3, 4) cho các ngày giao dịch quá khứ.
    target_dates: iterable các datetime.date.
    """
    sorted_dates = sorted(set(target_dates), reverse=True)
    if not sorted_dates or not bars_map:
        return pd.DataFrame()

    # Tiền xử lý dữ liệu và chỉ báo nhân quả theo ngày cho từng mã một lần
    prepared = {}
    for sym, bars in bars_map.items():
        t_list = bars.get("t", [])
        if len(t_list) < 35:
            continue
        o = np.asarray(bars["o"], dtype=float)
        h = np.asarray(bars["h"], dtype=float)
        l = np.asarray(bars["l"], dtype=float)
        c = np.asarray(bars["c"], dtype=float)
        v = np.asarray(bars["v"], dtype=float)
        t_arr = np.asarray(t_list, dtype=np.int64)
        dates = [datetime.fromtimestamp(int(ts), tz=VN_TZ).date() for ts in t_arr]
        date_to_idx = {d: i for i, d in enumerate(dates)}

        # Lọc trước các ngày cần xử lý: thỏa Nến Tháng (ĐK 1-5) HOẶC có nến Ngày tăng >= 1.5% (tiềm năng ĐK 6)
        target_entries = {}
        cp_record_indices = set()
        for target_d in sorted_dates:
            end_idx = date_to_idx.get(target_d)
            if end_idx is None or end_idx < 34 or (not allow_zero_vol and int(v[end_idx]) <= 0):
                continue
            first_m = end_idx
            while first_m > 0 and dates[first_m - 1].year == target_d.year and dates[first_m - 1].month == target_d.month:
                first_m -= 1
            o_m = float(o[first_m]) * price_scale
            c_m = float(c[end_idx]) * price_scale
            prev_m_c = float(c[first_m - 1]) * price_scale if first_m > 0 else o_m
            chg_m = ((c_m - prev_m_c) / prev_m_c * 100.0) if prev_m_c > 0 else 0.0
            is_month_buy = _is_month_buy_candle(o_m, c_m, chg_m, None)
            if is_month_buy:
                target_entries[target_d] = (end_idx, True, f"🟢 Mua ({chg_m:+.1f}%)")
                cp_record_indices.add(end_idx)
            else:
                prev_c_val = float(c[end_idx - 1])
                ret_1d_tmp = ((float(c[end_idx]) - prev_c_val) / prev_c_val * 100.0) if prev_c_val > 0 else 0.0
                if keep_all or (float(c[end_idx]) > float(o[end_idx]) and ret_1d_tmp >= 1.5):
                    target_entries[target_d] = (end_idx, False, f"🔴 Bán ({chg_m:+.1f}%)")
                    cp_record_indices.add(end_idx)

        if not target_entries:
            continue

        c_vnd = c * price_scale
        md_all, sd_all, hd_all = _calc_ema_macd(c_vnd)
        rsi_all = calc_rsi_series(c_vnd, 14)
        cp_snapshots = _calc_chartprime_sr_boxes(
            o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0,
            record_indices=cp_record_indices
        ) if cp_record_indices else {}

        prepared[sym] = {
            "o": o, "h": h, "l": l, "c": c, "v": v, "t": t_arr,
            "c_vnd": c_vnd,
            "target_entries": target_entries,
            "cp_snapshots": cp_snapshots,
            "md": md_all, "sd": sd_all, "hd": hd_all,
            "rsi": rsi_all,
            "latest_close_vnd": round(float(c_vnd[-1]), 2) if price_scale == 1.0 else round(float(c_vnd[-1])),
        }

    records = []
    for target_d in sorted_dates:
        date_str = target_d.strftime("%d/%m/%Y")
        timing_lbl = f"Phiên {target_d.strftime('%d/%m')}"

        for sym, p in prepared.items():
            entry = p["target_entries"].get(target_d)
            if entry is None:
                continue
            end_idx, is_month_buy, month_candle_desc = entry

            o_arr, h_arr, l_arr, c_arr, v_arr, t_arr = p["o"], p["h"], p["l"], p["c"], p["v"], p["t"]
            vol = int(v_arr[end_idx])

            sub_bars = {
                "o": o_arr[:end_idx + 1],
                "h": h_arr[:end_idx + 1],
                "l": l_arr[:end_idx + 1],
                "c": c_arr[:end_idx + 1],
                "v": v_arr[:end_idx + 1],
                "t": t_arr[:end_idx + 1],
            }
            w_stats = _calc_weekly_stats(
                sub_bars["o"], sub_bars["h"], sub_bars["l"], sub_bars["c"], sub_bars["v"], sub_bars["t"]
            )

            # 1 & 2. MACD Ngày (1D) và Tuần (1W) tại ngày target_d
            m_d = float(p["md"][end_idx])
            s_d = float(p["sd"][end_idx])
            h_d = float(p["hd"][end_idx])
            m_d1 = float(p["md"][end_idx - 1])
            h_d1 = float(p["hd"][end_idx - 1])
            h_d2 = float(p["hd"][end_idx - 2])

            df_w = w_stats["df_w"]
            if df_w is not None and len(df_w) >= 2:
                mw_arr, sw_arr, hw_arr = _calc_ema_macd(df_w["c"].values * price_scale)
                m_w, s_w, h_w = float(mw_arr[-1]), float(sw_arr[-1]), float(hw_arr[-1])
                m_w1, s_w1, h_w1 = float(mw_arr[-2]), float(sw_arr[-2]), float(hw_arr[-2])
            else:
                m_w = s_w = h_w = m_w1 = s_w1 = h_w1 = None

            if is_month_buy:
                cond_old, cond_new, day_detail = evaluate_macd_conditions(
                    m_w, s_w, h_w, m_w1, s_w1, h_w1, m_d, s_d, h_d, m_d1, h_d1, h_d2
                )
            else:
                cond_old, cond_new, day_detail = False, False, "Nến tháng đỏ (Riêng ĐK 6 & 7)"

            # 3, 4, 5, 6 & 7. Volume-Trend OB, ChartPrime Boxes & Nhận diện ngày đầu ĐK 6 / ĐK 7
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
            cp_d = p["cp_snapshots"].get(end_idx)
            if cp_d is not None and is_month_buy:
                cp_w = _get_cp_weekly(df_w)
                is_match, info = check_condition_3_break_or_retest(
                    sub_bars, timing_label=timing_lbl, precomputed_cp_d=cp_d, precomputed_w_stats=w_stats, precomputed_cp_w=cp_w
                )
                if is_match:
                    cond_sr_ob = True
                    sr_ob_type = info.get("type", "")
                    sr_ob_info = info
                    sr_ob_detail = info.get("desc", "")

                is_near, near_info = check_condition_4_near_break_res(
                    sub_bars, m_w=m_w, s_w=s_w, m_d=m_d, s_d=s_d,
                    precomputed_cp_d=cp_d, precomputed_w_stats=w_stats
                )
                if is_near:
                    cond_near_break = True
                    near_break_detail = near_info.get("desc", "")

                is_exp, exp_info = check_condition_5_explosive(
                    sub_bars, precomputed_cp_d=cp_d, precomputed_w_stats=w_stats, precomputed_cp_w=cp_w
                )
                if is_exp:
                    cond_explosive = True
                    explosive_detail = exp_info.get("desc", "")

            is_early, early_info = check_condition_6_early_quality(
                sub_bars,
                precomputed_hd=p["hd"][:end_idx + 1],
                precomputed_rsi=p["rsi"][:end_idx + 1],
                precomputed_md=p["md"][:end_idx + 1],
                precomputed_sd=p["sd"][:end_idx + 1],
                precomputed_w_stats=w_stats,
            )
            if is_early:
                cond_early_rev = True
                early_rev_type = early_info.get("type", "")
                early_rev_detail = early_info.get("desc", "")

            if cond_early_rev or cond_sr_ob:
                is_dk7, dk7_info = check_condition_7_box_bottom_dk6(
                    sub_bars,
                    precomputed_cp_d=cp_d,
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
                    continue
                filter_cond_badge = "📊 Theo dõi"
                filter_cond_key = "watch"
                cond_rank = 100

            c_vnd_slice = p["c_vnd"][:end_idx + 1]
            raw_close = float(c_vnd_slice[-1])
            close_vnd = round(raw_close, 2) if price_scale == 1.0 else round(raw_close)
            prev_c_vnd = float(c_vnd_slice[-2]) if len(c_vnd_slice) >= 2 else raw_close
            change_pct = round((raw_close - prev_c_vnd) / prev_c_vnd * 100.0, 2) if prev_c_vnd > 0 else 0.0

            latest_close_vnd = p["latest_close_vnd"]
            after_pct = round((latest_close_vnd - raw_close) / raw_close * 100.0, 2) if raw_close > 0 else 0.0

            rsi_raw = float(p["rsi"][end_idx])
            rsi_val = round(rsi_raw, 2) if not np.isnan(rsi_raw) else 0.0
            rec_badge, ma_osc_str = _calc_historical_rating(c_vnd_slice, rsi_raw, m_d, s_d)

            if keep_all and (not day_detail or day_detail.startswith("Nến tháng đỏ")):
                c_d = get_hist_color_4c(h_d, h_d1)
                c_d1 = get_hist_color_4c(h_d1, h_d2)
                pos_str = "Trên cam" if m_d > s_d else "Dưới cam"
                day_detail_out = f"{c_d1} ➔ {c_d} ({pos_str})"
            else:
                day_detail_out = day_detail if day_detail else "Tuần cắt lên"

            tv_sym = tv_symbol_map.get(sym, f"HOSE:{sym}") if tv_symbol_map else f"HOSE:{sym}"

            records.append({
                "Ngày": date_str,
                "_date": target_d.isoformat(),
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
                "Xem Biểu đồ TV": f"https://vn.tradingview.com/chart/xKsA49eB/?symbol={tv_sym}",
                "Giá (đ)": close_vnd,
                "Thay đổi (%)": change_pct,
                "Giá mới nhất (đ)": latest_close_vnd,
                "Sau tín hiệu (%)": after_pct,
                "Khối lượng": vol,
                "MACD (1W)": round(m_w, 2) if m_w is not None else 0.0,
                "Signal (1W)": round(s_w, 2) if s_w is not None else 0.0,
                "Histogram (1W)": round(h_w, 2) if h_w is not None else 0.0,
                "MACD (1D)": round(m_d, 2),
                "Signal (1D)": round(s_d, 2),
                "Histogram (1D)": round(h_d, 2),
                "Chi tiết Ngày": day_detail_out,
                "RSI": rsi_val,
                "Tên Doanh Nghiệp": desc_map.get(sym, ""),
            })

    return pd.DataFrame(records)

def scan_historical_hourly_bars(
    hourly_bars_map,
    daily_bars_map,
    desc_map,
    target_dates,
    price_scale=1.0,
    keep_all=True,
    allow_zero_vol=True,
    tv_symbol_map=None,
    session_tz_map=None,
):
    """
    Quét lại bộ lọc đa điều kiện trên khung 1 Giờ (1H / 1D / 1W) cho các ngày giao dịch quá khứ.
    target_dates: iterable các datetime.date theo múi giờ VN_TZ.
    """
    target_date_set = set(target_dates)
    if not target_date_set or not hourly_bars_map:
        return pd.DataFrame()

    records = []
    for sym, bars in hourly_bars_map.items():
        t_list = bars.get("t", [])
        if len(t_list) < 35:
            continue
        o = np.asarray(bars["o"], dtype=float)
        h = np.asarray(bars["h"], dtype=float)
        l = np.asarray(bars["l"], dtype=float)
        c = np.asarray(bars["c"], dtype=float)
        v = np.asarray(bars["v"], dtype=float)
        t_arr = np.asarray(t_list, dtype=np.int64)
        tz_obj = _get_tz((session_tz_map or {}).get(sym) or bars.get("tz"))
        dt_vn_list = [datetime.fromtimestamp(int(ts), tz=VN_TZ) for ts in t_arr]

        target_indices = [
            idx for idx, dt_vn in enumerate(dt_vn_list)
            if idx >= 34 and dt_vn.date() in target_date_set and (allow_zero_vol or int(v[idx]) > 0)
        ]
        if not target_indices:
            continue

        c_scaled = c * price_scale
        mh_all, sh_all, hh_all = _calc_ema_macd(c_scaled)
        rsi_all = calc_rsi_series(c_scaled, 14)
        cp_record_indices = {idx for idx in target_indices if idx >= 204}
        cp_snapshots = _calc_chartprime_sr_boxes(
            o, h, l, c, v, lookback=20, vol_len=2, box_width=1.0,
            record_indices=cp_record_indices
        ) if cp_record_indices else {}

        df_d_full = _daily_bars_to_df((daily_bars_map or {}).get(sym), tz_obj)
        latest_close_val = round(float(c_scaled[-1]), 2) if price_scale == 1.0 else round(float(c_scaled[-1]))
        tv_sym = tv_symbol_map.get(sym, f"HOSE:{sym}") if tv_symbol_map else f"HOSE:{sym}"

        for end_idx in reversed(target_indices):
            dt_vn = dt_vn_list[end_idx]
            dt_str = dt_vn.strftime("%d/%m/%Y %H:%M")
            timing_lbl = f"Nến {dt_vn.strftime('%d/%m %H:%M')}"

            sub_bars = {
                "o": o[:end_idx + 1],
                "h": h[:end_idx + 1],
                "l": l[:end_idx + 1],
                "c": c[:end_idx + 1],
                "v": v[:end_idx + 1],
                "t": t_arr[:end_idx + 1],
                "tz": tz_obj,
            }
            d_stats = _calc_daily_stats_from_hourly(
                sub_bars["o"], sub_bars["h"], sub_bars["l"], sub_bars["c"], sub_bars["v"], sub_bars["t"],
                daily_bars=df_d_full, session_tz=tz_obj
            )
            df_d = d_stats["df_d"]

            # Nến Tuần (1W) nhân quả tại thời điểm nến 1H
            if df_d is not None and len(df_d) >= 1:
                iso_wks = [ts.isocalendar()[:2] for ts in df_d.index]
                curr_wk = iso_wks[-1]
                first_w_idx = len(iso_wks) - 1
                while first_w_idx > 0 and iso_wks[first_w_idx - 1] == curr_wk:
                    first_w_idx -= 1
                o_w = float(df_d["o"].iloc[first_w_idx]) * price_scale
                c_w = float(df_d["c"].iloc[-1]) * price_scale
                prev_w_c = float(df_d["c"].iloc[first_w_idx - 1]) * price_scale if first_w_idx > 0 else o_w
                chg_w = ((c_w - prev_w_c) / prev_w_c * 100.0) if prev_w_c > 0 else 0.0
                is_week_buy = _is_month_buy_candle(o_w, c_w, chg_w, None)
            else:
                chg_w = 0.0
                is_week_buy = bool(float(c[end_idx]) >= float(o[end_idx]))

            if not is_week_buy and not keep_all:
                prev_c_val = float(c[end_idx - 1])
                ret_1h_tmp = ((float(c[end_idx]) - prev_c_val) / prev_c_val * 100.0) if prev_c_val > 0 else 0.0
                if not (float(c[end_idx]) > float(o[end_idx]) and ret_1h_tmp >= 0.5):
                    continue

            week_candle_desc = f"🟢 Mua ({chg_w:+.1f}%)" if is_week_buy else f"🔴 Bán ({chg_w:+.1f}%)"

            # MACD 1H & 1D tại thời điểm end_idx
            m_h = float(mh_all[end_idx])
            s_h = float(sh_all[end_idx])
            h_h = float(hh_all[end_idx])
            m_h1 = float(mh_all[end_idx - 1])
            h_h1 = float(hh_all[end_idx - 1])
            h_h2 = float(hh_all[end_idx - 2])

            if df_d is not None and len(df_d) >= 2:
                md_arr, sd_arr, hd_arr = _calc_ema_macd(df_d["c"].values * price_scale)
                m_d, s_d, h_d = float(md_arr[-1]), float(sd_arr[-1]), float(hd_arr[-1])
                m_d1, s_d1, h_d1 = float(md_arr[-2]), float(sd_arr[-2]), float(hd_arr[-2])
            else:
                m_d = s_d = h_d = m_d1 = s_d1 = h_d1 = None

            if is_week_buy:
                cond_old, cond_new, hour_detail = evaluate_macd_conditions(
                    m_d, s_d, h_d, m_d1, s_d1, h_d1, m_h, s_h, h_h, m_h1, h_h1, h_h2
                )
            else:
                cond_old, cond_new, hour_detail = False, False, "Nến tuần đỏ (Riêng ĐK 6 & 7)"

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

            cp_h = cp_snapshots.get(end_idx)
            cp_d = _get_cp_weekly(df_d) if (cp_h is not None and is_week_buy) else None
            if cp_h is not None and is_week_buy:
                is_match, info = check_condition_3_break_or_retest(
                    sub_bars,
                    timing_label=timing_lbl,
                    precomputed_cp_d=cp_h,
                    precomputed_w_stats=d_stats,
                    precomputed_cp_w=cp_d,
                    base_tf="1H",
                    session_tz=tz_obj,
                )
                if is_match:
                    cond_sr_ob = True
                    sr_ob_type = info.get("type", "")
                    sr_ob_info = info
                    sr_ob_detail = info.get("desc", "")

                is_near, near_info = check_condition_4_near_break_res(
                    sub_bars,
                    m_w=m_d, s_w=s_d, m_d=m_h, s_d=s_h,
                    precomputed_cp_d=cp_h,
                    precomputed_w_stats=d_stats,
                    base_tf="1H",
                    session_tz=tz_obj,
                )
                if is_near:
                    cond_near_break = True
                    near_break_detail = near_info.get("desc", "")

                is_exp, exp_info = check_condition_5_explosive(
                    sub_bars,
                    precomputed_cp_d=cp_h,
                    precomputed_w_stats=d_stats,
                    precomputed_cp_w=cp_d,
                    base_tf="1H",
                    session_tz=tz_obj,
                )
                if is_exp:
                    cond_explosive = True
                    explosive_detail = exp_info.get("desc", "")

            is_early, early_info = check_condition_6_early_quality(
                sub_bars,
                precomputed_hd=hh_all[:end_idx + 1],
                precomputed_rsi=rsi_all[:end_idx + 1],
                precomputed_md=mh_all[:end_idx + 1],
                precomputed_sd=sh_all[:end_idx + 1],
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
                    sub_bars,
                    precomputed_cp_d=cp_h,
                    precomputed_cond6=(cond_early_rev, early_info),
                    precomputed_cond3=(cond_sr_ob, sr_ob_info),
                    base_tf="1H",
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
                    continue
                filter_cond_badge = "📊 Theo dõi"
                filter_cond_key = "watch"
                cond_rank = 100

            c_slice = c_scaled[:end_idx + 1]
            raw_close = float(c_slice[-1])
            close_val = round(raw_close, 2) if price_scale == 1.0 else round(raw_close)
            prev_c_val = float(c_slice[-2]) if len(c_slice) >= 2 else raw_close
            change_pct = round((raw_close - prev_c_val) / prev_c_val * 100.0, 2) if prev_c_val > 0 else 0.0
            after_pct = round((latest_close_val - raw_close) / raw_close * 100.0, 2) if raw_close > 0 else 0.0

            rsi_raw = float(rsi_all[end_idx])
            rsi_val = round(rsi_raw, 2) if not np.isnan(rsi_raw) else 0.0
            rec_badge, ma_osc_str = _calc_historical_rating(c_slice, rsi_raw, m_h, s_h)

            if keep_all and (not hour_detail or hour_detail.startswith("Nến tuần đỏ")):
                c_h = get_hist_color_4c(h_h, h_h1)
                c_h1 = get_hist_color_4c(h_h1, h_h2)
                pos_str = "Trên cam" if m_h > s_h else "Dưới cam"
                hour_detail_out = f"{c_h1} ➔ {c_h} ({pos_str})"
            else:
                hour_detail_out = hour_detail if hour_detail else "Ngày cắt lên"

            records.append({
                "Ngày": dt_str,
                "_date": dt_vn.strftime("%Y-%m-%d %H:%M:%S"),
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
                "Xem Biểu đồ TV": f"https://vn.tradingview.com/chart/xKsA49eB/?symbol={tv_sym}",
                "Giá (đ)": close_val,
                "Thay đổi (%)": change_pct,
                "Giá mới nhất (đ)": latest_close_val,
                "Sau tín hiệu (%)": after_pct,
                "Khối lượng": int(v[end_idx]),
                "MACD (1D)": round(m_d, 2) if m_d is not None else 0.0,
                "Signal (1D)": round(s_d, 2) if s_d is not None else 0.0,
                "Histogram (1D)": round(h_d, 2) if h_d is not None else 0.0,
                "MACD (1H)": round(m_h, 2),
                "Signal (1H)": round(s_h, 2),
                "Histogram (1H)": round(h_h, 2),
                "Chi tiết 1H": hour_detail_out,
                "RSI": rsi_val,
                "Tên Doanh Nghiệp": desc_map.get(sym, ""),
            })

    return pd.DataFrame(records)

class TradingViewScreener:
    def __init__(self, username="quanvcb@gmail.com", password="Quochien@2021"):
        self.username = username
        self.password = password
        self.session = requests.Session()
        self.session.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Referer": "https://vn.tradingview.com/"
        })
        self.is_logged_in = False
        self.user_info = None

    def login(self):
        """Đăng nhập vào tài khoản TradingView để lấy phiên làm việc"""
        login_url = "https://www.tradingview.com/accounts/signin/"
        payload = {
            "username": self.username,
            "password": self.password,
            "remember": "true"
        }
        try:
            res = self.session.post(login_url, data=payload, timeout=15)
            if res.status_code == 200:
                data = res.json()
                if "error" in data and not data["error"]:
                    self.is_logged_in = True
                    self.user_info = data.get("user", {})
                    username = self.user_info.get("username", self.username)
                    print(f"✅ Đăng nhập TradingView thành công! Tài khoản: {username}")
                    return True
                else:
                    print(f"⚠️ Đăng nhập không thành công: {data.get('error')}")
            else:
                print(f"⚠️ Phản hồi đăng nhập HTTP {res.status_code}")
        except Exception as e:
            print(f"❌ Lỗi kết nối đăng nhập: {e}")
        return False

    def fetch_all_daily_bars(self, symbols):
        """Tải dữ liệu nến ngày đồng thời (parallel) từ hệ thống DChart"""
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

        bars_dict = {}
        with ThreadPoolExecutor(max_workers=25) as executor:
            results = executor.map(_fetch_one, symbols)
            for sym, data in results:
                if data:
                    bars_dict[sym] = data
        return bars_dict

    def scan_macd_weekly_hose(self, min_volume=0):
        """
        Quét toàn bộ cổ phiếu sàn HOSE và lọc kết hợp 3 điều kiện:
        - Điều kiện 1 (cũ): Tuần MACD cắt lên Signal.
        - Điều kiện 2 (mới): Tuần MACD hướng lên & nằm trên Signal, Hist đổi màu;
                             Ngày Hist đổi màu, MACD hướng lên Signal.
        - Điều kiện 3 (mới thêm): Kết hợp Volume-Trend Order Block Engine & SR Breaks and Resets:
                                 Tìm cổ phiếu theo Ngày đang ở điểm Break Res HOẶC Gần Đáy Hộp Xanh (Hướng lên).
        """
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
                "change",                   # 3: % Thay đổi giá
                "volume",                   # 4: Khối lượng giao dịch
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
            print("⏳ Đang truy vấn bảng dữ liệu toàn diện sàn HOSE từ TradingView Scanner API...")
            res = self.session.post(scan_url, json=payload, timeout=20)
            if res.status_code != 200:
                print(f"❌ Lỗi truy vấn bộ lọc (HTTP {res.status_code}): {res.text[:100]}")
                return pd.DataFrame()

            data = res.json()
            items = data.get("data", [])
            print(f"✅ Đã nhận phản hồi từ TradingView: {len(items)} mã niêm yết.")

            active_symbols = [
                it["d"][0] for it in items
                if len(it.get("d", [])) >= 28 and it["d"][0] and it["d"][4] and it["d"][4] >= 10000
                and (
                    _is_month_buy_candle(it["d"][24], it["d"][25], it["d"][26], it["d"][27])
                    or (it["d"][3] is not None and it["d"][3] >= 1.4)
                )
            ]
            print(f"⚡ Đang phân tích chỉ báo Volume-Trend OB, ChartPrime & ĐK 6 cho {len(active_symbols)} mã tiềm năng...")
            daily_bars_map = self.fetch_all_daily_bars(active_symbols)

            records = []
            for item in items:
                d = item.get("d", [])
                if len(d) < 28:
                    continue

                symbol = d[0]
                name = d[1]
                close = d[2]
                change = d[3]
                volume = d[4]

                m_d, s_d, h_d = d[5], d[6], d[7]
                m_d1, s_d1, h_d1 = d[8], d[9], d[10]
                m_d2, s_d2, h_d2 = d[11], d[12], d[13]

                m_w, s_w, h_w = d[14], d[15], d[16]
                m_w1, s_w1, h_w1 = d[17], d[18], d[19]

                rsi = d[20]
                rec_str = rating_to_text(d[21])
                rec_ma = rating_to_text(d[22])
                rec_osc = rating_to_text(d[23])
                ma_osc_desc = f"MA: {rec_ma}, Dao động: {rec_osc}"

                o_m, c_m, chg_m, rec_m = d[24], d[25], d[26], d[27]

                # 0. ĐIỀU KIỆN LỌC CHUNG CHO ĐK 1-5: NẾN THÁNG PHẢI LÀ NẾN MUA (Riêng ĐK 6 & 7 xét cả nến tháng đỏ)
                is_month_buy = _is_month_buy_candle(o_m, c_m, chg_m, rec_m)
                if not is_month_buy and not (change is not None and change >= 1.4 and symbol in daily_bars_map):
                    continue

                if is_month_buy:
                    month_candle_desc = f"🟢 Mua ({chg_m:+.1f}%)" if chg_m is not None else "🟢 Mua"
                    # 1 & 2. KIỂM TRA ĐIỀU KIỆN 1 (CŨ) & ĐIỀU KIỆN 2 (MỚI):
                    cond_old, cond_new, day_status_desc = evaluate_macd_conditions(
                        m_w, s_w, h_w, m_w1, s_w1, h_w1, m_d, s_d, h_d, m_d1, h_d1, h_d2
                    )
                else:
                    month_candle_desc = f"🔴 Bán ({chg_m:+.1f}%)" if chg_m is not None else "🔴 Bán"
                    cond_old, cond_new, day_status_desc = False, False, "Nến tháng đỏ (Riêng ĐK 6 & 7)"

                # 3, 4, 5, 6 & 7. KIỂM TRA ĐIỀU KIỆN 3, 4, 5, 6 & 7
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
                bars = daily_bars_map.get(symbol)
                if bars:
                    if is_month_buy:
                        is_match, info = check_condition_3_break_or_retest(bars)
                        if is_match:
                            cond_sr_ob = True
                            sr_ob_type = info.get("type", "")
                            sr_ob_info = info
                            sr_ob_detail = info.get("desc", "")
                        # 4. KIỂM TRA ĐIỀU KIỆN 4: Cổ phiếu SẮP BREAK RES (đang nén lực trong/sát Hộp Đỏ)
                        is_near, near_info = check_condition_4_near_break_res(
                            bars, m_w=m_w, s_w=s_w, m_d=m_d, s_d=s_d
                        )
                        if is_near:
                            cond_near_break = True
                            near_break_detail = near_info.get("desc", "")
                        # 5. KIỂM TRA ĐIỀU KIỆN 5: Cổ phiếu SẮP BÙNG NỔ (Hộp xanh + Vol > 2x TB10)
                        is_exp, exp_info = check_condition_5_explosive(bars)
                        if is_exp:
                            cond_explosive = True
                            explosive_detail = exp_info.get("desc", "")
                    # 6. KIỂM TRA ĐIỀU KIỆN 6: NHẬN DIỆN NGÀY ĐẦU SÓNG (Cả khi Nến Tháng đỏ)
                    is_early, early_info = check_condition_6_early_quality(bars)
                    if is_early:
                        cond_early_rev = True
                        early_rev_type = early_info.get("type", "")
                        early_rev_detail = early_info.get("desc", "")
                    # 7. KIỂM TRA ĐIỀU KIỆN 7: Chỉ so giá thấp nhất đối với ngày đạt ĐK 6 hoặc ĐK 3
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

                # Phân loại nhãn vào cột 'ĐK Lọc'
                filter_cond_label, filter_cond_key, cond_rank = classify_filter_conditions(
                    cond_old, cond_new, cond_sr_ob, sr_ob_type, cond_near_break, cond_explosive, cond_early_rev, cond_dk7
                )
                if filter_cond_label is None:
                    continue  # Không thỏa mãn điều kiện nào thì bỏ qua

                tv_link = f"https://vn.tradingview.com/chart/xKsA49eB/?symbol=HOSE:{symbol}"

                records.append({
                    "Mã CP": symbol,
                    "ĐK Lọc": filter_cond_label,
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
                    "_cond_rank": cond_rank,
                    "Xếp hạng kỹ thuật": rec_str,
                    "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)": sr_ob_detail if sr_ob_detail else "Chưa xuất hiện",
                    "Chi tiết ĐK 4 (Sắp Break Res)": near_break_detail if near_break_detail else "Chưa xuất hiện",
                    "Chi tiết ĐK 5 (Sắp Bùng Nổ)": explosive_detail if explosive_detail else "Chưa xuất hiện",
                    "Chi tiết ĐK 6 (Đảo chiều sớm / ST)": early_rev_detail if early_rev_detail else "Chưa xuất hiện",
                    "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1D)": dk7_detail if dk7_detail else "Chưa xuất hiện",
                    "Đánh giá MA / Dao động": ma_osc_desc,
                    "Link TradingView": tv_link,
                    "Xem Biểu đồ TV": tv_link,
                    "Giá (VNĐ)": close,
                    "Giá (đ)": close,
                    "Thay đổi (%)": round(change, 2) if change is not None else 0.0,
                    "Khối lượng": int(volume) if volume is not None else 0,
                    "MACD (1W)": round(m_w, 2) if m_w is not None else 0,
                    "Signal (1W)": round(s_w, 2) if s_w is not None else 0,
                    "Histogram (1W)": round(h_w, 2) if h_w is not None else 0,
                    "MACD (1D)": round(m_d, 2) if m_d is not None else 0,
                    "Signal (1D)": round(s_d, 2) if s_d is not None else 0,
                    "Histogram (1D)": round(h_d, 2) if h_d is not None else 0,
                    "Chi tiết Ngày": day_status_desc if day_status_desc else "N/A",
                    "RSI": round(rsi, 2) if rsi is not None else 0,
                    "Tên Doanh Nghiệp": name
                })

            df = pd.DataFrame(records)
            if not df.empty:
                rank_map = {
                    "MUA MẠNH": 1,
                    "MUA": 2,
                    "TRUNG TÍNH": 3,
                    "BÁN": 4,
                    "BÁN MẠNH": 5
                }
                df["_rec_rank"] = df["Xếp hạng kỹ thuật"].map(lambda x: rank_map.get(x, 99))
                df["_dk7_dist"] = pd.to_numeric(df["dk7_dist_pct"], errors="coerce").fillna(999999.0)
                df = (
                    df.sort_values(
                        by=["_cond_rank", "_dk7_dist", "_rec_rank", "RSI"],
                        ascending=[True, True, True, False],
                    )
                    .drop(columns=["_cond_rank", "_rec_rank", "_dk7_dist"])
                    .reset_index(drop=True)
                )

            if not df.empty and min_volume > 0:
                df = df[df["Khối lượng"] >= min_volume].reset_index(drop=True)

            return df

        except Exception as e:
            print(f"❌ Lỗi khi quét bộ lọc: {e}")
            import traceback
            traceback.print_exc()
            return pd.DataFrame()

def main():
    print("=" * 110)
    print("📈 TRADINGVIEW REALTIME STOCK SCREENER - VNINDEX (HOSE)")
    print("🎯 BỘ LỌC ĐA ĐIỀU KIỆN (Tối ưu cho hiển thị Điện thoại & Máy tính)")
    print("   ★ [ĐIỀU KIỆN CHUNG (ĐK 1-5)]: Nến Tháng (1M) bắt buộc phải là NẾN MUA (Riêng ĐK 6 & 7 xét cả khi Nến Tháng đỏ).")
    print("   1. [ĐIỀU KIỆN CŨ]: Tuần (1W) MACD Xanh cắt lên Signal Cam.")
    print("   2. [ĐIỀU KIỆN MỚI]: Tuần (1W) MACD Xanh hướng lên & trên Signal Cam, Histogram đổi màu;")
    print("                        Ngày (1D) Histogram đổi màu, MACD Xanh hướng lên Signal Cam.")
    print("   3. [ĐIỀU KIỆN 3 (MỚI)]: Kết hợp Volume-Trend Order Block Engine & SR Breaks and Resets")
    print("                           -> Tìm cổ phiếu đang ở điểm BREAK RES hoặc GẦN ĐÁY HỘP XANH ĐÃ HÌNH THÀNH (Khung Tuần 1W & Ngày 1D, Nến tuần & ngày xanh, Tổng Buy từ ngày tạo hộp > 50%).")
    print("   4. [ĐIỀU KIỆN 4 (SẮP BREAK RES)]: Cổ phiếu chưa Break Res nhưng đang nén lực trong/sát Hộp Đỏ (<= 3.0% tới mép trên),")
    print("                                      Nến Tuần & Ngày xanh, MACD > Signal (1W & 1D), Mua tuần >= 55%, Mua 5 phiên >= 60%, Vol5 >= 0.85x.")
    print("   5. [ĐIỀU KIỆN 5 (SẮP BÙNG NỔ)]: Như Gần Đáy Hộp Xanh (1W/1D, Nến Tuần & Ngày xanh, Buy hộp > 50%, không sát Hộp Đỏ),")
    print("                                    nhưng không giới hạn mức tăng giá từ đáy Hộp Xanh và Vol hôm nay > 2x TB 10 phiên liền trước.")
    print("   6. [ĐIỀU KIỆN 6 (NGÀY ĐẦU SÓNG >8%/3P)]: Hình thái 1 (Bứt phá): Ngày & Tuần xanh, Vol > ngày liền trước, tăng >= 2.5%, top 30%, vượt đỉnh 5P, >SMA20, MACD>Sig, Hist tăng.")
    print("   7. [ĐIỀU KIỆN 7 (ĐK 3/6 GẦN ĐÁY HỘP 1D)]: Chỉ xét ngày đạt ĐK 6 hoặc ĐK 3 và có Hộp ChartPrime 1D hiện tại (Xanh/Đỏ);")
    print("                                            Low ngày hiện tại (T) phải thấp nhất kể từ sau ngày đáy hộp (chưa có phiên sau đáy hộp thấp hơn Low[T]), sắp xếp từ gần nhất đến xa nhất.")
    print("=" * 110)

    screener = TradingViewScreener()
    print("\n🔐 Đang kết nối tài khoản TradingView...")
    screener.login()

    print("\n⚡ Đang thực hiện quét toàn bộ cổ phiếu sàn HOSE qua TradingView & DChart...")
    df_result = screener.scan_macd_weekly_hose(min_volume=0)

    if df_result.empty:
        print("⚠️ Hiện tại chưa có mã nào thỏa mãn điều kiện hoặc có lỗi khi tải.")
        return

    print(f"\n🎉 Tìm thấy {len(df_result)} cổ phiếu thỏa mãn các tiêu chí lọc:")
    print("-" * 130)
    
    show_cols = [
        "Mã CP", 
        "ĐK Lọc",
        "Nến Tháng",
        "Chi tiết ĐK 3 (Break / Đáy Hộp Xanh)",
        "Chi tiết ĐK 4 (Sắp Break Res)",
        "Chi tiết ĐK 5 (Sắp Bùng Nổ)",
        "Chi tiết ĐK 6 (Đảo chiều sớm / ST)",
        "Chi tiết ĐK 7 (ĐK 3/6 Đáy hộp 1D)",
        "Xếp hạng kỹ thuật", 
        "Giá (VNĐ)", 
        "Thay đổi (%)", 
        "Khối lượng",
        "Link TradingView"
    ]
    print(df_result[show_cols].to_string(index=False))
    print("-" * 130)

    # Thống kê số lượng
    c_br = len(df_result[(df_result["is_sr"] == True) & (df_result["sr_type"] == "Break Res")])
    c_near = len(df_result[df_result["is_near_break"] == True])
    c_exp = len(df_result[df_result["is_explosive"] == True])
    c_early = len(df_result[df_result["is_early_rev"] == True])
    c_dk7 = len(df_result[df_result["is_dk7"] == True])
    c_box = len(df_result[(df_result["is_sr"] == True) & (df_result["sr_type"].str.contains("Đáy Hộp Xanh", na=False))])
    c_new = len(df_result[df_result["is_new"] == True])
    c_old = len(df_result[df_result["is_old"] == True])
    print(f"\n📊 Thống kê: {len(df_result)} tổng mã | {c_br} mã Break Res | {c_near} mã Sắp Break Res (ĐK 4) | {c_exp} mã Sắp Bùng Nổ (ĐK 5) | {c_early} mã Đảo chiều sớm/ST (ĐK 6) | {c_dk7} mã ĐK 7 (Đáy hộp 1D) | {c_box} mã Gần Đáy Hộp Xanh | {c_new} mã ĐK mới | {c_old} mã ĐK cũ.")

    output_csv = "ket_qua_loc_tradingview.csv"
    df_result.to_csv(output_csv, index=False, encoding="utf-8-sig")
    print(f"💾 Đã lưu kết quả chi tiết ra file: {output_csv}")

    try:
        with open("screener_cache.json", "w", encoding="utf-8") as f:
            df_result.to_json(f, orient="records", force_ascii=False, indent=2)
        print("💾 Đã cập nhật bộ nhớ đệm web: screener_cache.json")
    except Exception as e:
        print(f"⚠️ Lỗi lưu cache: {e}")

if __name__ == "__main__":
    main()
