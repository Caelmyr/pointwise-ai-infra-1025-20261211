from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, urlsplit
import json

from .taps.contracts import Observation, Scope
from .workorders.service import RejectedReturn

LINKS = ('GET /healthz', 'GET /routes', 'POST /capture', 'GET /case',
         'POST /dispatch', 'POST /return', 'GET /order', 'GET /tap',
         'GET /migration', 'GET /returns')


def dispatch(archive, orders, verb, route, body):
    parsed = urlsplit(route)
    try:
        pairs = parse_qsl(parsed.query, keep_blank_values=True, max_num_fields=8)
        args = dict(pairs)
        if len(args) != len(pairs):
            raise ValueError('duplicate HTTP field')
        match verb, parsed.path:
            case 'GET', '/healthz':
                return 200, {'status': 'ok'}
            case 'GET', '/routes':
                return 200, {'routes': LINKS}
            case 'POST', '/capture':
                return 201, archive.add(args['case'], [body])
            case 'GET', '/case':
                return 200, archive.read(args['case'], args.get('checksum'))
            case 'POST', '/dispatch':
                return 201, orders.open(args['case'], Scope(**json.loads(body)))
            case 'POST', '/return':
                try:
                    return 200, orders.submit(args['incident'], Observation(**json.loads(body)))
                except RejectedReturn as exc:
                    return 422, {'error': exc.reason, 'attempt': exc.attempt, 'incident': args['incident']}
            case 'GET', '/order':
                return 200, orders.get(args['incident'])
            case 'GET', '/tap':
                return 200, orders.pool.status(args['incident'])
            case 'GET', '/migration':
                return 200, archive.migrations(args['case'], args.get('batch'), args.get('span'))
            case 'GET', '/returns':
                return 200, orders.rejected_returns(args['incident'])
        return 404, {'error': 'route not found'}
    except KeyError as exc:
        return 404, {'error': str(exc)}
    except (ValueError, TypeError) as exc:
        return 422, {'error': str(exc)}


def run(archive, orders, host, port):
    class Routes(BaseHTTPRequestHandler):
        def respond(self):
            try:
                length = int(self.headers.get('Content-Length', 0))
                if not 0 <= length <= 2**22:
                    code, payload = 413, {'error': 'request exceeds capture body range'}
                    self.close_connection = True
                else:
                    code, payload = dispatch(archive, orders, self.command, self.path, self.rfile.read(length))
            except ValueError:
                code, payload = 400, {'error': 'invalid length header'}
            message = json.dumps(payload, ensure_ascii=False).encode()
            self.send_response(code)
            self.send_header('Content-Type', 'application/json; charset=utf-8')
            self.send_header('Content-Length', str(len(message)))
            self.end_headers()
            self.wfile.write(message)

        do_GET = do_POST = respond

    with ThreadingHTTPServer((host, port), Routes) as server:
        server.serve_forever()
