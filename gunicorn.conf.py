import multiprocessing

bind = "0.0.0.0:8000"
workers = 4 * multiprocessing.cpu_count() + 1
worker_class = "gthread"
threads = 4
max_requests = 2000
max_requests_jitter = 200
timeout = 60
graceful_timeout = 30
keepalive = 5
preload_app = True
accesslog = "-"
errorlog = "-"
loglevel = "info"
