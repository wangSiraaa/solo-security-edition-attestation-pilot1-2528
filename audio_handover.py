#!/usr/bin/env python3
"""新开发线入口：python3 audio_handover.py [state_root]

运行合成朗读样件夜班交班的端到端演练；不传参时状态写入
./.audio-handover-state/。
"""

from audio_drill.demo import main

if __name__ == "__main__":
    raise SystemExit(main())
