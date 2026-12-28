from gunicorn.glogging import Logger


class QuietLogger(Logger):
    def access(self, resp, req, environ, request_time):
        if environ.get("PATH_INFO") != "/healthz":
            super().access(resp, req, environ, request_time)


bind = "0.0.0.0:8080"
# One process shares the Prometheus cache. A speed test holds a thread for 40 s.
workers = 1
threads = 8
timeout = 60
worker_tmp_dir = "/dev/shm"
accesslog = "-"
# The path without its query, which carries the OIDC code on the callback
access_log_format = '%(h)s "%(m)s %(U)s" %(s)s %(b)s %(M)sms'
logger_class = QuietLogger
# Its socket would need a writable home directory
control_socket_disable = True
