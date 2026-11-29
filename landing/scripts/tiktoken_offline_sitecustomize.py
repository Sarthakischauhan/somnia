# Local screenshot setup only: tiktoken can't download its encoding files here, so token
# counts are estimated at ~4 characters per token. Somnia's code is unchanged.
import math
try:
    import tiktoken
    class _Approx:
        name = "approx"
        def encode(self, text, **_):
            return list(range(math.ceil(len(text) / 4)))
    tiktoken.get_encoding = lambda name: _Approx()
except Exception:
    pass
