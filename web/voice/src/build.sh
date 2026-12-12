#!/bin/sh
# head.html + engine.js + ui.js -> ../index.html (claude.ai 아티팩트에도 같은 파일 하나로 올림)
cd "$(dirname "$0")"
{ cat head.html; echo '<script>'; cat engine.js; echo '</script>'; echo '<script>'; cat ui.js; echo '</script>'; echo '</body></html>'; } > ../index.html
