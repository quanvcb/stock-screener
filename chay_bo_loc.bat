@echo off
chcp 65001 >nul
echo ===================================================================================
echo   HỆ THỐNG LỌC CỔ PHIẾU REALTIME TRADINGVIEW (HOSE - ĐA KHUNG & ĐA CHỈ BÁO)
echo   Tiêu chí:
echo   - ĐK 1 (Cũ): Tuần MACD Xanh cắt lên Signal Cam.
echo   - ĐK 2 (Mới): Tuần MACD Xanh > Cam hướng lên, Hist đổi màu.
echo                 Ngày Hist đổi màu, MACD Xanh hướng lên Cam.
echo   - ĐK 3 (MỚI): Volume-Trend Order Block Engine + SR Breaks and Resets
echo                 (Tìm các cổ phiếu theo Ngày đang ở điểm Break Res bứt phá kháng cự)
echo   - ĐK 4 (SẮP BREAK RES): Cảnh báo sớm cổ phiếu đang nén lực trong/sát Hộp Đỏ (<= 3%%),
echo                           Tuần & Ngày xanh, MACD > Signal (1W & 1D), Mua >= 55-60%%.
echo   - ĐK 5 (SẮP BÙNG NỔ): Như Gần Đáy Hộp Xanh (1W/1D), không giới hạn mức tăng giá
echo                         từ đáy hộp và Vol hôm nay > 2x bình quân 10 phiên liền trước.
echo   - ĐK 6 (NGÀY ĐẦU SÓNG): (6A - Bứt phá) Ngày ^& Tuần xanh, tăng ^>= 2.5%%, vượt đỉnh 5P, ^> SMA20, MACD ^> Sig, Hist tăng, Vol ^> 2x TB20;
echo                           HOẶC (6B - Đảo chiều đáy) ^<= SMA20, giảm ^>= 10%% (60P), xanh ^>= 1.5%%, Hist tăng + (Đỏ đậm-^>nhạt / cắt EMA9), Vol ^>= 1x TB20.
echo   - ĐK 7 (ĐK 5/6 GẦN ĐÁY HỘP 1D): Chỉ xét ngày đạt ĐK 6 hoặc ĐK 5, so sánh Low ngày hiện tại với Low thấp nhất trong hộp 1D hiện tại và sắp xếp từ gần nhất đến xa nhất.
echo ===================================================================================
echo.
echo [1] Chạy Web Dashboard trực tuyến (Giao diện Web Streamlit)
echo [2] Quét nhanh trên màn hình Console (Lưu kết quả ra CSV)
echo.
set /p opt="Vui lòng chọn [1 hoặc 2]: "

if "%opt%"=="1" (
    echo.
    echo Đang khởi động Web Dashboard trên trình duyệt...
    streamlit run tv_dashboard_web.py
) else (
    echo.
    echo Đang quét dữ liệu từ TradingView & DChart...
    python tv_screener_realtime.py
    pause
)
