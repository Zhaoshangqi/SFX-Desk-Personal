import io
import json

import pytest

from sfx_model_kit import desktop_worker


class Service:
    def dispatch(self, method, params):
        return {'ok': True}


def events(capsys):
    return [json.loads(line.split(': ', 1)[1]) for line in capsys.readouterr().err.splitlines()
            if line.startswith('SFX worker lifecycle: ')]


def test_eof_exit_records_last_method_without_private_parameters(capsys):
    payload = b'{"version":1,"id":"last","method":"health","params":{"private":"secret-text"}}\n'
    output = io.StringIO()
    desktop_worker.serve(io.BytesIO(payload), output, Service())
    records = events(capsys)
    assert records[0]['reason'] == 'input_eof'
    assert records[0]['inputEofReason'] == 'stream_eof'
    assert records[0]['frames'] == 1
    assert records[0]['lastRequest'] == {'id': 'last', 'method': 'health'}
    assert records[0]['pid'] > 0 and records[0]['time']
    assert 'secret-text' not in json.dumps(records)
    assert json.loads(output.getvalue())['id'] == 'last'


def test_input_exception_is_logged_before_service_shutdown(capsys):
    class BrokenInput:
        def readline(self, size):
            raise OSError('test input failure')

    with pytest.raises(OSError, match='test input failure'):
        desktop_worker.serve(BrokenInput(), io.StringIO(), Service())
    records = events(capsys)
    assert records[0]['reason'] == 'input_read_error'
    assert records[0]['errorType'] == 'OSError'


def test_partial_frame_exit_is_not_reported_as_eof(capsys):
    desktop_worker.serve(io.BytesIO(b'{"version":1,"id":"partial"}'), io.StringIO(), Service())
    assert events(capsys)[0]['reason'] == 'partial_request'


def test_output_failure_logs_scheduler_failure(capsys):
    class BrokenOutput:
        def write(self, value):
            raise BrokenPipeError('test output failure')

        def flush(self):
            pass

    with pytest.raises(BrokenPipeError):
        desktop_worker.serve(io.BytesIO(b'{"version":1,"id":"output","method":"health"}\n'), BrokenOutput(), Service())
    assert any(record.get('errorType') == 'BrokenPipeError' for record in events(capsys))
