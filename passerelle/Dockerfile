FROM python:3.12-slim
RUN pip install --no-cache-dir requests pillow
WORKDIR /app
COPY passerelle.py .
CMD ["python", "-u", "passerelle.py"]
