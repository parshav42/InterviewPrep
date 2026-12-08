FROM ollama/ollama:0.40.13

ENV OLLAMA_MODELS=/models \
    OLLAMA_NO_CLOUD=1
COPY deploy/ollama/start.sh /usr/local/bin/start-interview-ollama
ENTRYPOINT ["sh", "/usr/local/bin/start-interview-ollama"]
CMD []
