"""Golden model of rtl/eth_signal_detect.v at window granularity."""


def window_model(active: list[bool], on_windows: int = 16, off_windows: int = 16) -> list[bool]:
    """``sd`` after each window, given which windows saw a hit."""
    sd, run, out = False, 0, []
    for a in active:
        if a == sd:
            run = 0
        else:
            run += 1
            if run == (off_windows if sd else on_windows):
                sd, run = not sd, 0
        out.append(sd)
    return out
