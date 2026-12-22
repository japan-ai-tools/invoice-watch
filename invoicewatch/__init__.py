"""取引先インボイス見張り(invoice-watch): 取引先の登録番号を国税庁の公表データと照らし、変わった取引先だけを返す。標準ライブラリだけ・通信しない。"""
from .report import format_precheck, format_text
from .watch import (ATTRIBUTION_API, ATTRIBUTION_DOWNLOAD, DOWNLOAD_COLUMNS, LOG_CSV_HEAD, changes_to_csv, check_log_header, check_partners, count_records, corporate_number,
                    data_as_of, decode_text, describe_columns, diff_results, diff_span, ending_to_ics, freshness, is_diff_name, load_partners_csv, load_public_file, load_public_records, log_rows_csv, merge_records,
                    partner_numbers, normalize_regno, precheck_partners, parse_amount, parse_period, period_gaps, read_download_zip, read_partners_csv, read_partners_file, read_xlsx_rows, status_on, transitional_rate)

__version__ = "0.3.31"
__all__ = ["ATTRIBUTION_API", "ATTRIBUTION_DOWNLOAD", "DOWNLOAD_COLUMNS", "LOG_CSV_HEAD", "changes_to_csv", "check_log_header", "check_partners",
           "corporate_number", "count_records", "data_as_of", "decode_text", "describe_columns", "diff_results", "diff_span", "ending_to_ics", "freshness", "format_precheck", "is_diff_name", "format_text", "load_partners_csv",
           "load_public_file", "load_public_records", "log_rows_csv", "merge_records", "normalize_regno", "parse_amount", "parse_period", "partner_numbers", "period_gaps", "precheck_partners", "read_download_zip", "read_partners_csv", "read_partners_file", "read_xlsx_rows", "status_on", "transitional_rate", "__version__"]
