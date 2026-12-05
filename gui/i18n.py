from __future__ import annotations

DEFAULT_LANG = "vi"

LANG_TO_DISPLAY = {
    "vi": "Tiếng Việt",
    "en": "English",
}

DISPLAY_TO_LANG = {v: k for k, v in LANG_TO_DISPLAY.items()}

TRANSLATIONS: dict[str, dict[str, str]] = {
    "vi": {
        "app_title": "Bank Job Scraper — Thu thập tin tuyển dụng IT & Vận hành Ngân hàng",
        "lang_label": "🌐 Ngôn ngữ / Language:",
        "btn_help": "❓ Hướng dẫn",
        "help_title": "Hướng dẫn nhanh — Bank Job Scraper",
        "help_body": (
            "1. LẦN ĐẦU TRÊN MÁY MỚI:\n"
            "   • Nhấn '🔧 Kiểm tra & Cài thư viện' để đảm bảo đủ thư viện.\n"
            "   • Nhấn '📶 Kiểm tra mạng' để đo tốc độ kết nối.\n\n"
            "2. CHẠY CÀO DỮ LIỆU:\n"
            "   • Chọn nguồn (mặc định đã chọn các nguồn hoạt động ổn định).\n"
            "   • Chọn ngân hàng ở bảng bên phải (mặc định: Top 15).\n"
            "   • Nhấn nút xanh '▶ Bắt đầu cào trực tiếp'. Nếu bật 'Tự động làm sạch & xuất', "
            "phần mềm sẽ tự xuất CSV, Parquet và Excel (.xlsx) khi cào xong.\n\n"
            "3. TẠM DỪNG / TIẾP TỤC / LỖI:\n"
            "   • Nếu bị ngắt giữa chừng, bật 'Tiếp tục từ điểm dừng' và nhấn Bắt đầu lại — "
            "các ngân hàng và URL đã xong sẽ được bỏ qua tự động.\n"
            "   • Dùng '🔄 Đặt lại điểm dừng' nếu muốn cào lại từ đầu nhưng giữ cache.\n"
            "   • Nếu máy yếu / hay lag, bật 'Chế độ tiết kiệm RAM/CPU' ở Cài đặt."
        ),
        # Sources frame
        "sources_title": "🌐 Nguồn dữ liệu",
        "live_sources_label": "Nguồn tin trực tiếp:",
        "src_ubank": "U&Bank (ub.com.vn)",
        "src_vietnamworks": "VietnamWorks (JSON API)",
        "src_topcv": "TopCV (topcv.vn)",
        "src_careerviet": "CareerViet (careerviet.vn)",
        "src_itviec": "ITviec (itviec.com)",
        "src_bank_portals": "Cổng tuyển dụng chính thức NH",
        "ubank_groups_label": "Nhóm ngành IT/Vận hành (U&Bank):",
        "grp_cntt_it": "CNTT / IT",
        "grp_data_ai": "Dữ liệu / AI",
        "grp_devops_ha_tang": "DevOps / Hạ tầng",
        "grp_an_ninh_thong_tin": "An ninh thông tin",
        "grp_the_digital_banking": "Thẻ / Digital Banking",
        "grp_van_hanh_operations": "Vận hành / Operations",
        "grp_thanh_toan_quoc_te": "Thanh toán quốc tế",
        "cb_auto_process": "Tự động làm sạch & xuất sau khi cào",
        "cb_resume_checkpoint": "Tiếp tục từ điểm dừng (Checkpoint)",
        "actions_label": "Tác vụ & Tiện ích:",
        "btn_process": "🧹  Xử lý & Xuất dữ liệu",
        "btn_wayback_probe": "🔍  Thăm dò Wayback CDX",
        "btn_wayback_scrape": "🕰️  Cào lịch sử Wayback",
        "btn_check_deps": "🔧  Kiểm tra & Cài thư viện",
        "btn_net_test": "📶  Kiểm tra kết nối mạng",
        # Settings frame
        "settings_title": "⚙ Cài đặt tham số",
        "cb_low_resource": "Chế độ ổn định (máy yếu / RAM thấp)",
        "low_resource_hint": "Giảm tần suất cập nhật UI, giải phóng RAM, tăng độ trễ và tắt trình duyệt để tránh treo máy.",
        "ui_scale_label": "Tỉ lệ giao diện (UI Scale):",
        "preset_label": "Chế độ tốc độ:",
        "preset_fast": "Nhanh",
        "preset_normal": "Bình thường",
        "preset_conservative": "Chậm",
        "delay_label": "Độ trễ mỗi yêu cầu (giây):",
        "min_label": "Tối thiểu:",
        "max_label": "Tối đa:",
        "network_label": "Mạng & Thử lại:",
        "timeout_label": "Timeout (s):",
        "retries_label": "Số lần thử lại:",
        "live_limits_label": "Giới hạn cào trực tiếp:",
        "max_per_bank_label": "Tin tối đa / NH / nguồn:",
        "max_pages_label": "Số trang tối đa / truy vấn:",
        "cb_use_browser": "Dùng trình duyệt SeleniumBase (UC)",
        "cb_headless": "Chạy ẩn trình duyệt (Headless)",
        "wb_section_label": "Wayback Machine (2019–2026):",
        "wb_year_range_label": "Khoảng năm:",
        "wb_cdx_limit_label": "Giới hạn CDX / miền:",
        "wb_max_pages_label": "Số trang tải tối đa:",
        "wb_probe_limit_label": "Mẫu thăm dò / miền:",
        "wb_max_429_label": "Dừng sau N lỗi 429 liên tiếp:",
        "cb_wb_boards": "Quét trang việc làm",
        "cb_wb_portals": "Quét cổng tuyển dụng NH",
        "cb_wb_fetch_only": "Chỉ tải CDX còn chờ (--fetch-only)",
        "proc_section_label": "Làm sạch & Loại trùng (Offline):",
        "proc_year_range_label": "Lọc năm:",
        "cb_keep_non_it": "Giữ cả tin ngoài IT/Vận hành",
        "cb_export_excel": "Xuất thêm file Excel (.xlsx)",
        "jaccard_label": "Ngưỡng Jaccard loại trùng:",
        "title_body_label": "Ngưỡng Trùng tiêu đề + nội dung:",
        "paths_section_label": "Lưu trữ & Đầu ra (Di động):",
        "db_path_label": "Tệp SQLite cache thô:",
        "output_dir_label": "Thư mục xuất kết quả:",
        "btn_reset_paths": "↺ Khôi phục đường dẫn mặc định",
        "checkpoint_section_label": "Quản lý Điểm dừng & Cache:",
        "btn_reset_checkpoint": "🔄  Đặt lại điểm dừng",
        "btn_clear_cache": "🗑️  Xóa toàn bộ Cache",
        "summary_empty": "Chưa có dữ liệu trong cache.",
        "summary_text": "Cache thô: {ok:,} trang hợp lệ ({err:,} lỗi)\nĐiểm dừng xong: {ckpt_done:,} tác vụ | CDX chờ: {cdx_pending:,}/{cdx_total:,}\nĐã làm sạch: {cleaned:,} tin IT/Ops",
        "dialog_select_db": "Chọn tệp SQLite raw cache",
        "dialog_select_out": "Chọn thư mục đầu ra",
        "confirm_reset_title": "Đặt lại điểm dừng?",
        "confirm_reset_body": "Thao tác này xóa lịch sử các tác vụ đã đánh dấu hoàn thành để lần cào sau chạy lại danh sách ngân hàng/nguồn.\nDữ liệu HTML thô trong cache vẫn được giữ nguyên.",
        "confirm_clear_title": "Xóa toàn bộ Cache thô?",
        "confirm_clear_body": "CẢNH BÁO: Thao tác này sẽ xóa toàn bộ trang HTML thô, chỉ mục Wayback CDX và điểm dừng trong SQLite.\nBạn có chắc chắn muốn làm lại từ đầu không?",
        # Banks & Preview frame
        "banks_title": "🏦 Ngân hàng mục tiêu",
        "tab_banks": "🏦 Ngân hàng",
        "tab_preview": "📊 Dữ liệu đã xử lý",
        "banks_count": "Đã chọn: {selected} / {total} ngân hàng",
        "btn_select_all": "✅ Tất cả",
        "btn_deselect_all": "❌ Bỏ chọn",
        "btn_big4": "🏛️ Big 4",
        "btn_top15": "⭐ Top 15",
        "btn_with_portal": "🌐 Có cổng",
        "filter_banks_placeholder": "Tìm theo mã (VCB, TCB), tên ngân hàng hoặc tên miền...",
        "badge_big4": "Big 4",
        "badge_tmcp": "TMCP",
        "badge_portal": "Cổng riêng",
        "bank_info_line": "Miền: {domains} | Thô: {raw_cnt} | Sạch: {clean_cnt}",
        "no_domains": "Chưa có cổng riêng",
        "preview_filter_placeholder": "Lọc tin đã xử lý theo ngân hàng, tiêu đề hoặc công nghệ...",
        "btn_refresh_preview": "🔄 Làm mới",
        "btn_prev_page": "◀ Trước",
        "btn_next_page": "Sau ▶",
        "preview_page_info": "Trang {page}/{total_pages}",
        "preview_summary": "Tìm thấy {shown} / {total} tin IT/Vận hành từ jobs_cleaned.parquet",
        "preview_empty": "Chưa có dữ liệu đã xử lý.\n\nHãy chạy cào dữ liệu hoặc nhấn 'Xử lý & Xuất dữ liệu'.",
        "preview_meta": "{date} ({date_src}) | {role} | Nguồn: {source} (x{src_cnt}) | Tech: {tech}",
        # Scrape frame
        "scrape_title": "⚡ Bảng điều khiển thu thập",
        "btn_start": "▶  Bắt đầu cào trực tiếp",
        "btn_running": "▶  Đang chạy...",
        "btn_pause": "⏸  Tạm dừng",
        "btn_resume": "▶  Tiếp tục",
        "btn_stop": "⏹  Dừng",
        "ready_label": "Sẵn sàng thu thập dữ liệu",
        "progress_label": "Tiến độ: {done}/{total} tác vụ ({pct:.0f}%)",
        "stat_tasks": "Tác vụ",
        "stat_fetched": "Đã tải",
        "stat_cached": "Trong cache",
        "stat_errors": "Lỗi",
        "stat_eta": "ETA",
        "speed_net": "📶 Mạng: {kbps:.1f} KB/s",
        "speed_rate": "⚡ Tốc độ: {ppm:.1f} tin/phút",
        "speed_action_idle": "Đang chờ lệnh",
        "heartbeat_waiting": "⏳ Đang chờ phản hồi mạng ({sec}s)...",
        "status_idle": "Đang chờ",
        "status_running": "Đang thực thi: {mode}...",
        "status_paused": "Đã tạm dừng",
        "status_resumed": "Đã tiếp tục",
        "status_stopping": "Đang dừng...",
        "status_stopped": "Đã dừng theo yêu cầu",
        "status_complete": "Hoàn tất!",
        "status_error": "Có lỗi xảy ra",
        "log_title": "📝 Nhật ký hoạt động",
        "btn_clear_log": "Xóa nhật ký",
        # Runtime logs, validation & friendly errors
        "warn_busy": "Một tác vụ khác đang chạy. Vui lòng đợi hoặc nhấn Dừng.",
        "warn_no_sources": "Chưa chọn nguồn dữ liệu nào! Hãy chọn ít nhất 1 nguồn ở thanh bên trái.",
        "warn_no_banks": "Chưa chọn ngân hàng nào! Hãy tích chọn ít nhất 1 ngân hàng.",
        "val_title": "Tham số chưa hợp lệ",
        "val_invalid_number": "Giá trị '{field}' phải là số nguyên hợp lệ.",
        "val_year_order": "Năm bắt đầu ({from_y}) không được lớn hơn năm kết thúc ({to_y}).",
        "val_empty_path": "Đường dẫn cache và thư mục đầu ra không được để trống.",
        "val_no_ubank_groups": "Đã chọn nguồn U&Bank nhưng chưa chọn nhóm ngành IT/Vận hành nào.",
        "deps_checking": "Đang kiểm tra các gói trong requirements.txt...",
        "deps_all_ok": "Tất cả {count} thư viện cần thiết đã được cài đặt đầy đủ!",
        "deps_missing_prompt": "Thiếu {count} thư viện: {pkgs}.\n\nBạn có muốn tự động cài đặt bằng pip ngay bây giờ không?",
        "deps_installing": "Đang cài đặt thư viện từ requirements.txt (vui lòng đợi)...",
        "deps_install_ok": "Cài đặt thư viện thành công! Tất cả gói đã sẵn sàng.",
        "deps_install_fail": "Cài đặt thất bại: {err}. Kiểm tra lại kết nối mạng hoặc quyền cài đặt Python.",
        "net_testing": "Đang kiểm tra kết nối tới các trang tuyển dụng...",
        "net_ok": "Kết nối tốt! {url} -> HTTP {status}, độ trễ {ms} ms, tốc độ ~{kbps:.1f} KB/s.",
        "net_fail": "Kiểm tra mạng thất bại: {err}",
        "net_item_ok": "[{label}] Kết nối tốt -> HTTP {status}, {ms} ms, ~{kbps:.1f} KB/s",
        "net_item_fail": "[{label}] Lỗi: {err}",
        "net_summary_ok": "Kiểm tra mạng hoàn tất: {ok_count}/{total_count} nguồn khả dụng (trung bình {ms} ms, ~{kbps:.1f} KB/s).",
        "net_summary_fail": "Kiểm tra mạng thất bại: 0/{total_count} nguồn phản hồi.",
        "err_offline": "Mất kết nối mạng hoặc không phân giải được tên miền (DNS). Hãy kiểm tra Wi-Fi/mạng của máy rồi thử lại. Chi tiết: {raw}",
        "err_timeout": "Máy chủ phản hồi quá chậm (Timeout). Hãy thử tăng 'Timeout (s)' hoặc giảm số lượng tin/bật Chế độ ổn định. Chi tiết: {raw}",
        "err_rate_limit": "Trang web đang giới hạn tần suất (HTTP 429). Hãy tăng Độ trễ (hoặc chọn Chế độ 'Chậm') và đợi vài phút trước khi chạy lại. Chi tiết: {raw}",
        "err_blocked": "Trang web yêu cầu xác minh chống bot / Cloudflare / CAPTCHA. Hãy thử tắt nguồn đó tạm thời hoặc bật 'Dùng trình duyệt SeleniumBase (UC)' và tắt Headless. Chi tiết: {raw}",
        "err_file_locked": "Không thể ghi file kết quả vì file đang được mở trong Excel (hoặc phần mềm khác). Hãy đóng file Excel và chạy lại 'Xử lý & Xuất dữ liệu'. Chi tiết: {raw}",
        "err_ssl": "Lỗi chứng chỉ bảo mật SSL khi kết nối tới máy chủ. Kiểm tra ngày giờ hệ thống hoặc mạng công ty/VPN. Chi tiết: {raw}",
        "err_generic": "Lỗi không mong đợi: {raw}",
        "log_start_live": "Bắt đầu cào trực tiếp: nguồn={sources}, số NH={n_banks}, tối đa {max_per_bank} tin/NH/nguồn, {max_pages} trang, checkpoint={resume}.",
        "log_start_probe": "Bắt đầu thăm dò Wayback CDX ({from_year}–{to_year}, mẫu {limit}/miền)...",
        "log_start_wayback": "Bắt đầu cào Wayback ({from_year}–{to_year}, max_pages={max_pages}, fetch_only={fetch_only})...",
        "log_start_process": "Bắt đầu làm sạch, chuẩn hóa ngân hàng, phân loại & loại trùng offline...",
        "log_auto_process_start": "Tự động chuyển sang bước làm sạch & xuất dữ liệu...",
        "log_live_done": "Hoàn tất cào trực tiếp: tìm thấy {discovered_links}, tải mới {fetched_ok}, bỏ qua cache {skipped_cached}, lỗi {failed}.",
        "log_probe_done": "Hoàn tất thăm dò Wayback CDX ({rows} mục). Đã lưu báo cáo tại {path}.",
        "log_wayback_done": "Hoàn tất Wayback: CDX={cdx}, tải mới={fetched_ok}, trùng digest={skipped_dup_digest}, lỗi={failed}.",
        "log_process_done": "Hoàn tất xử lý: đọc {raw_pages_read} trang -> giữ {post_dedup_kept} tin IT/Ops sạch (loại trùng {dups}).",
        "log_checkpoint_reset": "Đã đặt lại {count} điểm dừng. Lần chạy tiếp theo sẽ quét lại danh sách mục tiêu (vẫn tận dụng URL đã lưu trong cache).",
        "log_cache_cleared": "Đã xóa sạch toàn bộ cache SQLite và điểm dừng.",
        "log_stopped": "Đã dừng tác vụ bởi người dùng (tiến độ đã lưu an toàn).",
        "log_paused": "Đã tạm dừng.",
        "log_resumed": "Đã tiếp tục.",
        "log_open_folder_err": "Không thể mở thư mục: {err}",
        # Hover tooltips
        "tip_use_browser": (
            "Dùng trình duyệt Chrome thật (SeleniumBase UC) thay cho tải HTTP nhanh.\n"
            "• Khi nên bật: Khi trang web chặn tải tự động bằng Cloudflare/JavaScript.\n"
            "• Lưu ý: Chạy chậm hơn, tốn RAM hơn, và sẽ bỏ qua API JSON nhanh của VietnamWorks."
        ),
        "tip_headless": (
            "Ẩn cửa sổ Chrome chạy ngầm (chỉ dùng được khi đã bật SeleniumBase).\n"
            "• Nên TẮT nếu trang web hiện CAPTCHA hoặc ô xác minh con người để bạn tự bấm xác nhận bằng tay.\n"
            "• Chỉ nên BẬT khi chạy ổn định và không muốn cửa sổ Chrome hiện lên màn hình."
        ),
        "tip_low_resource": (
            "Tối ưu cho máy cấu hình yếu hoặc ít RAM:\n"
            "• Giảm tần suất làm mới giao diện và dọn bộ nhớ định kỳ.\n"
            "• Tự chuyển độ trễ sang mức Chậm (2.5–5.0s) và tắt chế độ trình duyệt SeleniumBase."
        ),
        "tip_delay": (
            "Thời gian nghỉ ngẫu nhiên giữa các lần gửi yêu cầu tải trang.\n"
            "• Độ trễ cao hơn giúp tránh bị trang web chặn tạm thời (lỗi HTTP 429) nhưng thời gian cào sẽ lâu hơn."
        ),
        "tip_network": (
            "Timeout: Thời gian chờ tối đa (giây) cho mỗi trang trước khi coi là lỗi mạng.\n"
            "Số lần thử lại: Số lần tự động tải lại khi gặp lỗi mạng tạm thời hoặc 429/5xx."
        ),
        "tip_live_limits": (
            "Tin tối đa / NH / nguồn: Giới hạn số tin thu thập cho mỗi ngân hàng trên từng trang tuyển dụng.\n"
            "Số trang tối đa: Số trang danh sách tìm kiếm sẽ duyệt cho mỗi ngân hàng/nhóm ngành."
        ),
        "tip_wayback_cdx": (
            "Wayback Machine CDX lưu danh sách các URL cũ (2019–2026) đã từng được lưu trữ.\n"
            "Giới hạn CDX/Mẫu thăm dò càng lớn thì tìm được càng nhiều URL lịch sử nhưng thời gian quét càng lâu."
        ),
        "tip_wb_429": (
            "Tự động dừng quét Wayback nếu gặp lỗi HTTP 429 (giới hạn IP từ web.archive.org) N lần liên tiếp,\n"
            "tránh để phần mềm bị treo chờ đợi vô ích. Đặt 0 để tắt giới hạn này."
        ),
        "tip_wb_fetch_only": (
            "Bỏ qua bước dò tìm danh sách URL mới trên Wayback CDX;\n"
            "chỉ tải nội dung HTML cho những URL đã tìm thấy và đang chờ trong SQLite cache."
        ),
        "tip_keep_non_it": (
            "Mặc định chỉ giữ tin IT & Vận hành (loại Giao dịch viên, Quan hệ KH, Tín dụng, Bảo vệ...).\n"
            "Bật mục này nếu bạn muốn xuất toàn bộ tin tuyển dụng kèm cột đánh dấu is_it_ops."
        ),
        "tip_export_excel": (
            "Ngoài file CSV và Parquet, xuất thêm file Excel (.xlsx) gồm 2 sheet:\n"
            "'Cleaned_Jobs' (dữ liệu đã làm sạch) và 'Coverage_Report' (bảng thống kê theo Ngân hàng × Năm)."
        ),
        "tip_jaccard": (
            "Ngưỡng độ tương đồng nội dung (0.50–0.95) để gộp các tin trùng lặp đăng chéo nhiều trang.\n"
            "Mặc định 0.80. Giảm xuống sẽ gộp mạnh tay hơn; tăng lên sẽ giữ nhiều biến thể hơn."
        ),
        "tip_title_body": (
            "Ngưỡng tương đồng áp dụng khi 2 tin trùng cùng Ngân hàng, cùng Năm và giống hệt Tiêu đề.\n"
            "Mặc định 0.65 giúp gộp tốt bản tóm tắt JSON-LD và bản mô tả đầy đủ."
        ),
        "tip_auto_process": (
            "Ngay sau khi cào trực tiếp xong (và không bị bấm Dừng), tự động chạy bước làm sạch,\n"
            "chuẩn hóa ngân hàng, phân loại IT/Ops, loại trùng và xuất ra CSV / Parquet / Excel."
        ),
        "tip_checkpoint": (
            "Lưu dấu các ngân hàng/nguồn đã hoàn thành và các URL đã tải vào SQLite.\n"
            "Nếu mất mạng hoặc tắt app giữa chừng, lần chạy sau sẽ tự động bỏ qua phần đã xong."
        ),
        "tip_reset_ckpt": (
            "Xóa đánh dấu các tác vụ đã xong để lần cào tới quét lại danh sách tin mới từ đầu,\n"
            "nhưng vẫn giữ nguyên nội dung HTML/JSON thô đã tải trong SQLite."
        ),
        "tip_clear_cache": (
            "Xóa vĩnh viễn toàn bộ trang HTML thô, danh sách Wayback CDX và điểm dừng trong SQLite\n"
            "để làm lại hoàn toàn từ đầu."
        ),
    },
    "en": {
        "app_title": "Bank Job Scraper — Vietnamese Bank IT & Operations Collector",
        "lang_label": "🌐 Ngôn ngữ / Language:",
        "btn_help": "❓ Guide",
        "help_title": "Quick Guide — Bank Job Scraper",
        "help_body": (
            "1. FIRST TIME ON A NEW PC:\n"
            "   • Click '🔧 Check & Install Libraries' to verify dependencies.\n"
            "   • Click '📶 Test Network' to check connectivity & download speed.\n\n"
            "2. SCRAPING DATA:\n"
            "   • Pick your sources (all working sources are checked by default).\n"
            "   • Select target banks on the right (Top 15 selected by default).\n"
            "   • Click green '▶ Start Live Scrape'. With 'Auto-process & export' checked, "
            "CSV, Parquet, and Excel (.xlsx) files are generated automatically when done.\n\n"
            "3. RESUME / CRASH RECOVERY / LOW-SPEC PC:\n"
            "   • If interrupted, keep 'Resume from checkpoint' checked and click Start again — "
            "completed tasks & URLs are skipped automatically.\n"
            "   • Use '🔄 Reset Checkpoints' to re-scan banks without wiping cached pages.\n"
            "   • Enable 'Stability Mode (low RAM/CPU)' in Settings on slower laptops."
        ),
        # Sources frame
        "sources_title": "🌐 Data Sources",
        "live_sources_label": "Live Job Sources:",
        "src_ubank": "U&Bank (ub.com.vn)",
        "src_vietnamworks": "VietnamWorks (JSON API)",
        "src_topcv": "TopCV (topcv.vn)",
        "src_careerviet": "CareerViet (careerviet.vn)",
        "src_itviec": "ITviec (itviec.com)",
        "src_bank_portals": "Official Bank Portals",
        "ubank_groups_label": "U&Bank IT/Ops Categories:",
        "grp_cntt_it": "IT / Software",
        "grp_data_ai": "Data / AI",
        "grp_devops_ha_tang": "DevOps / Infra",
        "grp_an_ninh_thong_tin": "Cybersecurity",
        "grp_the_digital_banking": "Cards / Digital Banking",
        "grp_van_hanh_operations": "IT Operations",
        "grp_thanh_toan_quoc_te": "Int'l Payments / SWIFT",
        "cb_auto_process": "Auto-process & export after live scrape",
        "cb_resume_checkpoint": "Resume from checkpoint",
        "actions_label": "Actions & Utilities:",
        "btn_process": "🧹  Process & Export Data",
        "btn_wayback_probe": "🔍  Probe Wayback CDX",
        "btn_wayback_scrape": "🕰️  Scrape Wayback History",
        "btn_check_deps": "🔧  Check & Install Libraries",
        "btn_net_test": "📶  Test Network Connection",
        # Settings frame
        "settings_title": "⚙ Parameters & Settings",
        "cb_low_resource": "Stability Mode (weak CPU / low RAM)",
        "low_resource_hint": "Throttles UI refreshes, frees memory periodically, uses safer delays, and disables heavy browser mode.",
        "ui_scale_label": "UI Scale:",
        "preset_label": "Pacing Preset:",
        "preset_fast": "Fast",
        "preset_normal": "Normal",
        "preset_conservative": "Conservative",
        "delay_label": "Request Delay (seconds):",
        "min_label": "Min:",
        "max_label": "Max:",
        "network_label": "Network & Retries:",
        "timeout_label": "Timeout (s):",
        "retries_label": "Max Retries:",
        "live_limits_label": "Live Scrape Limits:",
        "max_per_bank_label": "Max Jobs / Bank / Source:",
        "max_pages_label": "Max Pages / Query:",
        "cb_use_browser": "Use SeleniumBase Browser (UC)",
        "cb_headless": "Headless Browser Mode",
        "wb_section_label": "Wayback Machine (2019–2026):",
        "wb_year_range_label": "Year Range:",
        "wb_cdx_limit_label": "CDX Limit / Domain:",
        "wb_max_pages_label": "Max Snapshots to Fetch:",
        "wb_probe_limit_label": "Probe Limit / Domain:",
        "wb_max_429_label": "Stop After N Consecutive 429s:",
        "cb_wb_boards": "Include Job Boards",
        "cb_wb_portals": "Include Bank Portals",
        "cb_wb_fetch_only": "Fetch Pending CDX Only (--fetch-only)",
        "proc_section_label": "Cleaning & Deduplication (Offline):",
        "proc_year_range_label": "Year Filter:",
        "cb_keep_non_it": "Keep Non-IT/Ops Postings",
        "cb_export_excel": "Also export Excel (.xlsx)",
        "jaccard_label": "Dedup Body Jaccard Threshold:",
        "title_body_label": "Dedup Title + Body Threshold:",
        "paths_section_label": "Storage & Output Paths (Portable):",
        "db_path_label": "Raw SQLite Cache File:",
        "output_dir_label": "Output Directory:",
        "btn_reset_paths": "↺ Restore Default Portable Paths",
        "checkpoint_section_label": "Checkpoint & Cache Management:",
        "btn_reset_checkpoint": "🔄  Reset Checkpoints",
        "btn_clear_cache": "🗑️  Clear All Cache",
        "summary_empty": "No cached data yet.",
        "summary_text": "Raw cache: {ok:,} OK pages ({err:,} errors)\nCheckpoints done: {ckpt_done:,} tasks | CDX pending: {cdx_pending:,}/{cdx_total:,}\nCleaned IT/Ops jobs: {cleaned:,}",
        "dialog_select_db": "Select SQLite Raw Cache File",
        "dialog_select_out": "Select Output Directory",
        "confirm_reset_title": "Reset Checkpoints?",
        "confirm_reset_body": "This clears the completed-task checkpoint markers so your next scrape re-checks all selected banks/sources.\nCached HTML pages in SQLite are kept.",
        "confirm_clear_title": "Clear All Raw Cache?",
        "confirm_clear_body": "WARNING: This permanently deletes all scraped HTML/JSON pages, Wayback CDX records, and checkpoints in SQLite.\nAre you sure you want to start completely from scratch?",
        # Banks & Preview frame
        "banks_title": "🏦 Target Banks",
        "tab_banks": "🏦 Banks",
        "tab_preview": "📊 Cleaned Data",
        "banks_count": "Selected: {selected} / {total} banks",
        "btn_select_all": "✅ All",
        "btn_deselect_all": "❌ None",
        "btn_big4": "🏛️ Big 4",
        "btn_top15": "⭐ Top 15",
        "btn_with_portal": "🌐 Portals",
        "filter_banks_placeholder": "Filter by ticker (VCB, TCB), bank name, or domain...",
        "badge_big4": "Big 4",
        "badge_tmcp": "Private",
        "badge_portal": "Portal",
        "bank_info_line": "Domains: {domains} | Raw: {raw_cnt} | Clean: {clean_cnt}",
        "no_domains": "No dedicated portal",
        "preview_filter_placeholder": "Filter cleaned jobs by bank, title, or tech keyword...",
        "btn_refresh_preview": "🔄 Refresh",
        "btn_prev_page": "◀ Prev",
        "btn_next_page": "Next ▶",
        "preview_page_info": "Page {page}/{total_pages}",
        "preview_summary": "Matched {shown} / {total} cleaned IT/Ops postings from jobs_cleaned.parquet",
        "preview_empty": "No cleaned dataset yet.\n\nRun a scrape or click 'Process & Export Data'.",
        "preview_meta": "{date} ({date_src}) | {role} | Source: {source} (x{src_cnt}) | Tech: {tech}",
        # Scrape frame
        "scrape_title": "⚡ Scraping Controls",
        "btn_start": "▶  Start Live Scrape",
        "btn_running": "▶  Running...",
        "btn_pause": "⏸  Pause",
        "btn_resume": "▶  Resume",
        "btn_stop": "⏹  Stop",
        "ready_label": "Ready to scrape",
        "progress_label": "Progress: {done}/{total} tasks ({pct:.0f}%)",
        "stat_tasks": "Tasks",
        "stat_fetched": "Fetched",
        "stat_cached": "Cached",
        "stat_errors": "Errors",
        "stat_eta": "ETA",
        "speed_net": "📶 Net: {kbps:.1f} KB/s",
        "speed_rate": "⚡ Rate: {ppm:.1f} jobs/min",
        "speed_action_idle": "Waiting for task",
        "heartbeat_waiting": "⏳ Waiting on network ({sec}s)...",
        "status_idle": "Idle",
        "status_running": "Running: {mode}...",
        "status_paused": "Paused",
        "status_resumed": "Resumed",
        "status_stopping": "Stopping...",
        "status_stopped": "Stopped by user",
        "status_complete": "Complete!",
        "status_error": "Error occurred",
        "log_title": "📝 Activity Log",
        "btn_clear_log": "Clear Log",
        # Runtime logs, validation & friendly errors
        "warn_busy": "Another task is already running. Wait or click Stop.",
        "warn_no_sources": "No sources selected! Check at least 1 source on the left sidebar.",
        "warn_no_banks": "No banks selected! Select at least 1 target bank.",
        "val_title": "Invalid Parameters",
        "val_invalid_number": "Field '{field}' must be a valid integer.",
        "val_year_order": "Start year ({from_y}) cannot exceed end year ({to_y}).",
        "val_empty_path": "Cache file path and output directory cannot be empty.",
        "val_no_ubank_groups": "U&Bank is selected, so at least 1 IT/Ops category must be checked.",
        "deps_checking": "Checking packages in requirements.txt...",
        "deps_all_ok": "All {count} required packages are installed!",
        "deps_missing_prompt": "Missing {count} packages: {pkgs}.\n\nInstall them automatically via pip now?",
        "deps_installing": "Installing packages from requirements.txt (please wait)...",
        "deps_install_ok": "Packages installed successfully! Everything is ready.",
        "deps_install_fail": "Package install failed: {err}. Check internet access or Python permissions.",
        "net_testing": "Testing connection to Vietnamese job boards...",
        "net_ok": "Connection OK! {url} -> HTTP {status}, latency {ms} ms, speed ~{kbps:.1f} KB/s.",
        "net_fail": "Network test failed: {err}",
        "net_item_ok": "[{label}] OK -> HTTP {status}, {ms} ms, ~{kbps:.1f} KB/s",
        "net_item_fail": "[{label}] Failed: {err}",
        "net_summary_ok": "Network check complete: {ok_count}/{total_count} sources reachable (avg {ms} ms, ~{kbps:.1f} KB/s).",
        "net_summary_fail": "Network check failed: 0/{total_count} sources reachable.",
        "err_offline": "No internet connection or DNS lookup failed. Check Wi-Fi/network settings and retry. Details: {raw}",
        "err_timeout": "Server took too long to respond (Timeout). Try increasing 'Timeout (s)' or enabling Stability Mode. Details: {raw}",
        "err_rate_limit": "Site is rate-limiting requests (HTTP 429). Increase delays (or pick Conservative) and wait a few minutes. Details: {raw}",
        "err_blocked": "Site triggered bot/Cloudflare/CAPTCHA protection. Try disabling that source or enabling SeleniumBase Browser (non-headless). Details: {raw}",
        "err_file_locked": "Cannot write output file because it is currently open in Excel or another program. Close Excel and re-run Process & Export. Details: {raw}",
        "err_ssl": "SSL/TLS certificate error while connecting. Check your system clock or VPN/proxy. Details: {raw}",
        "err_generic": "Unexpected error: {raw}",
        "log_start_live": "Starting live scrape: sources={sources}, banks={n_banks}, max {max_per_bank} jobs/bank/source, {max_pages} pages, checkpoint={resume}.",
        "log_start_probe": "Starting Wayback CDX probe ({from_year}–{to_year}, limit {limit}/domain)...",
        "log_start_wayback": "Starting Wayback scrape ({from_year}–{to_year}, max_pages={max_pages}, fetch_only={fetch_only})...",
        "log_start_process": "Starting offline cleaning, bank normalization, classification & deduplication...",
        "log_auto_process_start": "Auto-running offline cleaning & export...",
        "log_live_done": "Live scrape finished: discovered={discovered_links}, fetched={fetched_ok}, skipped_cache={skipped_cached}, failed={failed}.",
        "log_probe_done": "Wayback CDX probe finished ({rows} targets). Saved to {path}.",
        "log_wayback_done": "Wayback finished: CDX={cdx}, fetched={fetched_ok}, dup_digest={skipped_dup_digest}, failed={failed}.",
        "log_process_done": "Processing complete: read {raw_pages_read} raw -> kept {post_dedup_kept} cleaned IT/Ops jobs ({dups} duplicates collapsed).",
        "log_checkpoint_reset": "Reset {count} checkpoints. Next run will re-scan targets (cached pages are still reused).",
        "log_cache_cleared": "Cleared all SQLite raw cache, CDX records, and checkpoints.",
        "log_stopped": "Task stopped by user (progress safely saved).",
        "log_paused": "Task paused.",
        "log_resumed": "Task resumed.",
        "log_open_folder_err": "Could not open folder: {err}",
        # Hover tooltips
        "tip_use_browser": (
            "Uses a real Chrome browser (SeleniumBase UC) instead of fast direct HTTP.\n"
            "• When to enable: Only if a site blocks automated requests with Cloudflare or JS challenges.\n"
            "• Trade-off: Much slower, uses more RAM, and skips the fast VietnamWorks JSON API."
        ),
        "tip_headless": (
            "Hides the Chrome window in the background (only available when SeleniumBase is enabled).\n"
            "• Keep OFF if you need to solve a CAPTCHA or Cloudflare check manually.\n"
            "• Turn ON only when scraping runs smoothly and you don't want Chrome popping up."
        ),
        "tip_low_resource": (
            "Optimizes stability for weak CPUs or low-RAM laptops:\n"
            "• Slows UI refresh polling, periodically frees memory (gc.collect),\n"
            "• Switches delays to Conservative (2.5–5.0s) and turns off heavy SeleniumBase browser mode."
        ),
        "tip_delay": (
            "Random wait interval between page requests.\n"
            "• Higher delays help prevent temporary IP blocks (HTTP 429) at the cost of slower scraping."
        ),
        "tip_network": (
            "Timeout: Maximum seconds to wait for a single page response.\n"
            "Max Retries: Automatic retry attempts on transient network or 429/5xx errors."
        ),
        "tip_live_limits": (
            "Max Jobs / Bank / Source: Caps how many job details are saved per bank on each site.\n"
            "Max Pages: Maximum search listing pages crawled per bank or category."
        ),
        "tip_wayback_cdx": (
            "Wayback CDX queries archived historical URLs (2019–2026) before downloading HTML.\n"
            "Higher limits find more historical postings but take longer to query."
        ),
        "tip_wb_429": (
            "Automatically stops Wayback queries after N consecutive HTTP 429 IP rate-limit errors\n"
            "so the scraper fails fast instead of hanging. Set to 0 to disable."
        ),
        "tip_wb_fetch_only": (
            "Skips querying Wayback CDX for new URLs;\n"
            "only downloads HTML snapshots for pending CDX URLs already stored in SQLite."
        ),
        "tip_keep_non_it": (
            "By default only IT & Operations roles are kept (tellers, sales, credit officers are filtered).\n"
            "Enable this to export all bank roles with an is_it_ops flag column."
        ),
        "tip_export_excel": (
            "Also writes a formatted Excel workbook (.xlsx) with two sheets:\n"
            "'Cleaned_Jobs' and 'Coverage_Report' (Bank × Year summary)."
        ),
        "tip_jaccard": (
            "Body shingle Jaccard similarity threshold (0.50–0.95) for merging cross-posted duplicates.\n"
            "Default 0.80. Lower merges more aggressively; higher keeps more variants."
        ),
        "tip_title_body": (
            "Relaxed similarity threshold used when two postings share the same Bank, Year, and Title.\n"
            "Default 0.65 cleanly merges short JSON-LD summaries with fuller board pages."
        ),
        "tip_auto_process": (
            "Automatically runs offline cleaning, bank normalization, role classification, deduplication,\n"
            "and CSV/Parquet/Excel export right after a live scrape finishes."
        ),
        "tip_checkpoint": (
            "Saves completed bank/source tasks and fetched URLs in SQLite.\n"
            "If interrupted by a crash or network drop, re-running resumes where you left off."
        ),
        "tip_reset_ckpt": (
            "Clears completed-task checkpoints so the next scrape re-scans targets for new listings,\n"
            "while keeping all previously cached raw HTML/JSON pages."
        ),
        "tip_clear_cache": (
            "Permanently deletes all cached HTML/JSON pages, Wayback CDX records, and checkpoints\n"
            "to restart completely from scratch."
        ),
    },
}


class I18n:
    """Simple runtime localization helper defaulting to Vietnamese ('vi')."""

    def __init__(self, lang: str = DEFAULT_LANG):
        self._lang = lang if lang in TRANSLATIONS else DEFAULT_LANG

    @property
    def lang(self) -> str:
        return self._lang

    def set_lang(self, lang: str) -> None:
        if lang not in TRANSLATIONS:
            raise ValueError(f"Unsupported language: {lang}")
        self._lang = lang

    def t(self, key: str, **kwargs: object) -> str:
        table = TRANSLATIONS.get(self._lang, TRANSLATIONS[DEFAULT_LANG])
        template = table.get(key) or TRANSLATIONS["en"].get(key) or key
        return template.format(**kwargs) if kwargs else template
