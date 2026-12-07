# Douyin request signing

DynaCut AI adapts the native `a_bogus`, SM3 and `x-secsdk-web-signature`
implementations from `Evil0ctal/Douyin_TikTok_Download_API` at commit
`4f0bed8483c35a980315d9c7b3a1d4a1119ad2b2`:

https://github.com/Evil0ctal/Douyin_TikTok_Download_API/tree/4f0bed8483c35a980315d9c7b3a1d4a1119ad2b2/src/dtk/signing/native

Upstream notice retained:

> Douyin_TikTok_Download_API
> Copyright 2021-2026 Evil0ctal and contributors
>
> Licensed under the Apache License, Version 2.0. The full text is in the
> LICENSE file next to this one.

Files changed by DynaCut AI:

- `abogus.py`: attribution header; the SM3 import is package-relative. The algorithm is unchanged.
- `sm3.py`: attribution header only.
- `websign.py`: attribution header only.

The session, request, parsing and download code in `dynasub/douyin.py` is
original DynaCut AI code and uses none of the upstream server, database,
scheduler, proxy pool or public API.
