"""Supported support attachments; all remain private and malware-scanned."""
TYPES = [("png", "PNG"), ("jpeg", "JPEG"), ("pdf", "PDF"), ("txt", "Text / logs"),
    ("images", "GIF, WebP, BMP, TIFF"), ("word", "Word / RTF"), ("excel", "Excel / CSV"),
    ("powerpoint", "PowerPoint"), ("opendocument", "OpenDocument"), ("data", "JSON / XML"),
    ("archives", "ZIP, 7z, RAR"), ("audio", "MP3, WAV, M4A, OGG"), ("video", "MP4, MOV, WebM, AVI")]
EXTENSIONS = {"png":[".png"], "jpeg":[".jpg", ".jpeg"], "pdf":[".pdf"], "txt":[".txt", ".log"],
    "images":[".gif", ".webp", ".bmp", ".tif", ".tiff"], "word":[".doc", ".docx", ".rtf"],
    "excel":[".xls", ".xlsx", ".csv"], "powerpoint":[".ppt", ".pptx"], "opendocument":[".odt", ".ods", ".odp"],
    "data":[".json", ".xml"], "archives":[".zip", ".7z", ".rar"], "audio":[".mp3", ".wav", ".m4a", ".ogg"],
    "video":[".mp4", ".mov", ".webm", ".avi"]}
MIMES = {".txt":"text/plain", ".log":"text/plain", ".csv":"text/csv", ".json":"application/json", ".xml":"application/xml",
    ".png":"image/png", ".jpg":"image/jpeg", ".jpeg":"image/jpeg", ".gif":"image/gif", ".webp":"image/webp", ".bmp":"image/bmp", ".tif":"image/tiff", ".tiff":"image/tiff", ".pdf":"application/pdf",
    ".doc":"application/msword", ".docx":"application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".rtf":"application/rtf",
    ".xls":"application/vnd.ms-excel", ".xlsx":"application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    ".ppt":"application/vnd.ms-powerpoint", ".pptx":"application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".odt":"application/vnd.oasis.opendocument.text", ".ods":"application/vnd.oasis.opendocument.spreadsheet", ".odp":"application/vnd.oasis.opendocument.presentation",
    ".zip":"application/zip", ".7z":"application/x-7z-compressed", ".rar":"application/vnd.rar",
    ".mp3":"audio/mpeg", ".wav":"audio/wav", ".m4a":"audio/mp4", ".ogg":"audio/ogg",
    ".mp4":"video/mp4", ".mov":"video/quicktime", ".webm":"video/webm", ".avi":"video/x-msvideo"}
PREVIEW_TYPES = {"text/plain", "image/png", "image/jpeg", "image/gif", "image/webp", "image/bmp", "application/pdf"}
