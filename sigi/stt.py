"""Writing Hebrew down on this PC: a small streaming speech model (zipformer2-66m-streaming-he) on plain onnxruntime.
It listens along while he talks, so when he stops only the last bit is left to do."""
import hashlib
import json
import threading
import time

import numpy as np

from sigi.core import DATA_DIR, log

RATE = 16000


def _banks(n=80, nfft=512, low=20.0, high=RATE / 2 - 400):
    mel = lambda f: 1127.0 * np.log(1 + np.asarray(f) / 700.0)
    pts = np.linspace(mel(low), mel(high), n + 2)[:, None]
    f = mel(np.arange(nfft // 2 + 1) * RATE / nfft)[None]
    lo, mid, hi = pts[:-2], pts[1:-1], pts[2:]
    return np.maximum(0, np.minimum((f - lo) / (mid - lo), (hi - f) / (hi - mid))).T.astype(np.float32)


BANKS = _banks()
WINDOW = (0.5 - 0.5 * np.cos(2 * np.pi * np.arange(400) / 399)).astype(np.float32) ** 0.85


def fbank(x, first, last):
    """Kaldi log-mel frames first..last-1 of float sound x (-1..1); the sound is mirrored before its start, silent after its end."""
    at = np.arange(first, last)[:, None] * 160 - 120 + np.arange(400)[None]
    at = np.where(at < 0, -at - 1, at)
    fr = np.where(at < len(x), x[np.minimum(at, len(x) - 1)], 0).astype(np.float32)
    fr -= fr.mean(axis=1, keepdims=True)
    fr = np.concatenate([fr[:, :1] * 0.03, fr[:, 1:] - 0.97 * fr[:, :-1]], axis=1) * WINDOW
    return np.log(np.maximum((np.abs(np.fft.rfft(fr, 512)) ** 2).astype(np.float32) @ BANKS, 1.1920929e-07))


def _log_softmax(x):
    x = x - x.max(axis=-1, keepdims=True)
    return x - np.log(np.exp(x).sum(axis=-1, keepdims=True))


class Hebrew:
    """The model. begin() starts a sentence."""
    BEAM = 4

    def __init__(self, folder, threads=4):
        import onnxruntime as ort

        def load(name, n):
            o = ort.SessionOptions()
            o.intra_op_num_threads, o.inter_op_num_threads, o.log_severity_level = n, 1, 3
            o.add_session_config_entry("session.intra_op.allow_spinning", "0")       # no busy cores between sentences
            return ort.InferenceSession(str(folder / name), o, providers=["CPUExecutionProvider"])
        self.enc, self.dec, self.join = load("encoder.int8.onnx", threads), load("decoder.int8.onnx", 1), load("joiner.int8.onnx", 1)
        info = self.enc.get_modelmeta().custom_metadata_map
        self.T, self.hop = int(info["T"]), int(info["decode_chunk_len"])
        self.xname, *states = self.enc.get_inputs()
        kinds = {"tensor(float)": np.float32, "tensor(int64)": np.int64}
        self.start = {s.name: np.zeros([d if isinstance(d, int) else 1 for d in s.shape], kinds[s.type]) for s in states}
        self.names = [s.name for s in states]
        self.jin = [i.name for i in self.join.get_inputs()]
        self.din = self.dec.get_inputs()[0].name
        self.words = {}
        for line in (folder / "tokens.txt").read_text(encoding="utf-8").splitlines():
            t, _, i = line.rstrip().rpartition(" ")
            self.words[int(i)] = t
        self._ctx = {}

    def encode(self, feats, state):
        out = self.enc.run(None, {self.xname.name: feats[None], **state})
        return out[0][0], dict(zip(self.names, out[1:]))

    def context(self, last2):
        c = self._ctx.get(last2)
        if c is None:
            if len(self._ctx) > 20000:
                self._ctx.clear()
            c = self._ctx[last2] = self.dec.run(None, {self.din: np.array([last2], np.int64)})[0].reshape(-1)
        return c

    def search(self, enc, hyps):
        """Beam search over encoder frames. hyps: {tokens: (log probability, sum of the tokens' own log probabilities)}."""
        for f in enc:
            keys = list(hyps)
            ctx = np.stack([self.context(k[-2:]) for k in keys])
            lp = _log_softmax(self.join.run(None, {self.jin[0]: np.repeat(f[None], len(keys), 0), self.jin[1]: ctx})[0])
            total = lp + np.array([hyps[k][0] for k in keys])[:, None]
            flat = total.reshape(-1)
            top = np.argpartition(flat, -self.BEAM)[-self.BEAM:]
            new = {}
            for j in top:
                h, t = divmod(int(j), lp.shape[1])
                own = hyps[keys[h]][1]
                k = keys[h]
                if t != 0 and self.words.get(t) != "<unk>":
                    k, own = k + (t,), own + float(lp[h, t])
                p = float(flat[j])
                new[k] = (np.logaddexp(new[k][0], p), max(new[k][1], own)) if k in new else (p, own)
            hyps = new
        return hyps

    def begin(self):
        return Sentence(self)

    def write(self, pcm):
        return [t for t, _ in self.begin().finish(pcm)]


class Sentence:
    """One sentence being said. hear() whatever was recorded so far (always from its start); finish() doesn't end it."""

    def __init__(self, model):
        self.m, self.n = model, 0
        self.state, self.hyps = dict(model.start), {(-1, 0): (0.0, 0.0)}

    def hear(self, pcm):
        """Take in what is new. Each piece of the sound is worked on once."""
        m = self.m
        x = None
        while (self.n * m.hop + m.T - 1) * 160 + 280 <= len(pcm):
            x = np.asarray(pcm, np.float32) / 32768 if x is None else x
            out, self.state = m.encode(fbank(x, self.n * m.hop, self.n * m.hop + m.T), self.state)
            self.hyps = m.search(out, self.hyps)
            self.n += 1

    def finish(self, pcm):
        """[(text, how sure 0..1)], best first."""
        self.hear(pcm)
        m, n, state, hyps = self.m, self.n, self.state, self.hyps
        x = np.asarray(pcm, np.float32) / 32768
        while n * m.hop * 160 < len(x) + 3200:              # (a little silence after the last word lets it come out)
            out, state = m.encode(fbank(x, n * m.hop, n * m.hop + m.T), state)
            hyps, n = m.search(out, hyps), n + 1
        return self._texts(hyps)

    def text(self):
        t = self._texts(self.hyps)
        return t[0][0] if t else ""

    def _texts(self, hyps):
        got = []
        for k, (_, own) in sorted(hyps.items(), key=lambda h: -h[1][0]):
            t = " ".join("".join(self.m.words.get(i, "") for i in k[2:]).replace("\u2581", " ").split())
            if t and t not in [g[0] for g in got]:
                got.append((t, float(np.exp(own / max(1, len(k) - 2)))))
        return got[:4]
