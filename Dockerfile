FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Open JTalk + ffmpeg (for fluxer voice playback) + runtime libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    open-jtalk \
    open-jtalk-mecab-naist-jdic \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

# MEI voice (preferred). Fallback to Nitech HTS voice if MEI download fails.
RUN set -eux; \
    mkdir -p /usr/share/hts-voice/mei; \
    curl -fsSL -o /usr/share/hts-voice/mei/mei_normal.htsvoice \
      "https://svn.code.sf.net/p/mmdagent/code/MMDAgent_Example/MMDAgent_Example-1.8/Voice/mei/mei_normal.htsvoice" \
      || true; \
    if [ ! -s /usr/share/hts-voice/mei/mei_normal.htsvoice ]; then \
      curl -fsSL -o /tmp/nitech.tar.gz \
        "https://downloads.sourceforge.net/project/open-jtalk/HTS%20voice/hts_voice_nitech_jp_atr503_m001-1.05/hts_voice_nitech_jp_atr503_m001-1.05.tar.gz"; \
      tar -xzf /tmp/nitech.tar.gz -C /tmp; \
      voice_path="$(find /tmp -name '*.htsvoice' -type f | head -n 1)"; \
      test -n "$voice_path"; \
      cp "$voice_path" /usr/share/hts-voice/mei/mei_normal.htsvoice; \
      rm -rf /tmp/nitech.tar.gz /tmp/hts_voice_nitech_jp_atr503_m001-1.05; \
    fi; \
    test -s /usr/share/hts-voice/mei/mei_normal.htsvoice

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "bot.py"]
