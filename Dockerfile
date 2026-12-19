FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# build the warehouse from data/input, then serve the dashboard
CMD python -m src.orchestration.run_batch --all --reset && \
    streamlit run dashboard/app.py --server.address=0.0.0.0 --server.port=8501
EXPOSE 8501
