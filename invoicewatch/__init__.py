"""取引先インボイス見張り(invoice-watch): 取引先の登録番号を国税庁の公表データと照らし、変わった取引先だけを返す。標準ライブラリだけ・通信しない。"""
from .report import format_text
from .watch import (ATTRIBUTION_API, ATTRIBUTION_DOWNLOAD, DOWNLOAD_COLUMNS, changes_to_csv, check_partners, count_records, data_as_of, decode_text,
                    describe_columns, diff_results, freshness, load_partners_csv, load_public_records, merge_records, normalize_regno, read_download_zip,
                    read_partners_csv, status_on)

__version__ = "0.3.4"
__all__ = ["ATTRIBUTION_API", "ATTRIBUTION_DOWNLOAD", "DOWNLOAD_COLUMNS", "changes_to_csv", "check_partners", "count_records", "data_as_of", "decode_text",
           "describe_columns", "diff_results", "freshness", "format_text", "load_partners_csv", "load_public_records", "merge_records", "normalize_regno",
           "read_download_zip", "read_partners_csv", "status_on", "__version__"]
