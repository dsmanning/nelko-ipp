FROM python:3.12-slim-bookworm AS ipp-builder
RUN apt-get update && apt-get install -y --no-install-recommends \
    git build-essential libssl-dev zlib1g-dev libjpeg-dev libpng-dev libavahi-client-dev \
    && rm -rf /var/lib/apt/lists/*
COPY ipp/failed-job.patch ipp/pwg-autotype.patch /tmp/
RUN git clone https://github.com/istopwg/ippsample.git /src \
    && git -C /src checkout 51637a8d51eb04cf424b5504aa2866b87a7fa4ce \
    && git -C /src submodule update --init --depth 1 \
    && cd /src && patch -p1 < /tmp/failed-job.patch && patch -p1 < /tmp/pwg-autotype.patch \
    && cd /src && ./configure --disable-gssapi \
    && make -C libcups/cups -j2 \
    && make -C server -j2
COPY ipp/pwg-to-pnm.c /tmp/pwg-to-pnm.c
RUN cc -I/src/libcups /tmp/pwg-to-pnm.c -L/src/libcups/cups -lcups3 -o /tmp/pwg-to-pnm

FROM python:3.12-slim-bookworm
RUN apt-get update \
    && apt-get install -y --no-install-recommends cups-ipp-utils poppler-utils libavahi-client3 \
    && rm -rf /var/lib/apt/lists/*
RUN python -m pip install --no-cache-dir \
    'nelko-pm230 @ https://codeload.github.com/an21p/nelko-pm230-driver/tar.gz/935c7908ccbf24412402c8841c1881cd243ccc7f'
COPY --from=ipp-builder /src/server/ippserver /usr/local/bin/ippserver
COPY --from=ipp-builder /tmp/pwg-to-pnm /usr/local/bin/pwg-to-pnm
COPY --from=ipp-builder /src/libcups/cups/libcups3.so.3 /usr/local/lib/libcups3.so.3
RUN ldconfig
COPY nelko_ipp/ /opt/nelko/nelko_ipp/
ENV PYTHONPATH=/opt/nelko
COPY ipp/printer.conf /etc/nelko/pm230.conf
COPY ipp/pm270.conf /etc/nelko/pm270.conf
COPY entrypoint.sh pm230-print /usr/local/bin/
RUN chmod 0755 /usr/local/bin/entrypoint.sh /usr/local/bin/pm230-print
ENTRYPOINT ["/usr/local/bin/entrypoint.sh"]
