FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

# Open JTalk + ffmpeg (for fluxer voice playback) + runtime libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    open-jtalk \
    open-jtalk-mecab-naist-jdic \
    hts-voice-nitech-jp-atr503-m001 \
    ca-certificates \
    && rm -rf /var/lib/apt/lists/*

# MEI voice (common free voice). Try to fetch if not present via package mirror; fallback script handles missing.
RUN set -eux; \
    mkdir -p /usr/share/hts-voice/mei; \
    if [ ! -f /usr/share/hts-voice/mei/mei_normal.htsvoice ]; then \
      apt-get update && apt-get install -y --no-install-recommends wget unzip; \
      wget -q -O /tmp/mei.zip "https://sourceforge.net/projects/mmdagent/files/MMDAgent_Example/MMDAgent_Example-1.8/MMDAgent_Example-1.8.zip/download" || true; \
      if [ -f /tmp/mei.zip ]; then \
        unzip -jo /tmp/mei.zip "MMDAgent_Example-1.8/Voice/mei/mei_normal.htsvoice" -d /usr/share/hts-voice/mei || true; \
      fi; \
      rm -f /tmp/mei.zip; \
      apt-get purge -y --auto-remove wget unzip || true; \
      rm -rf /var/lib/apt/lists/*; \
    fi; \
    # Fallback to nitech voice if mei is unavailable
    if [ ! -f /usr/share/hts-voice/mei/mei_normal.htsvoice ] && [ -f /usr/share/hts-voice/nitech-jp-atr503-m001/nitech_jp_atr503_m001.htsvoice ]; then \
      ln -sf /usr/share/hts-voice/nitech-jp-atr503-m001/nitech_jp_atr503_m001.htsvoice /usr/share/hts-voice/mei/mei_normal.htsvoice; \
    fi

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

CMD ["python", "bot.py"]
