#!/usr/bin/env python3
"""
batch_label.py — 全库图片内容识别（分批自动续跑，v2.3）

循环所有分类，每批 100 张识别+重命名，限速防 API 限流。
幂等：已识别（有 labels）的自动跳过；中断后重跑继续。

用法:
  python batch_label.py                 # 全库跑完为止
  python batch_label.py --sleep 0.6     # 调整请求间隔
"""
import os, sys, json, time, argparse
from pathlib import Path

SCRIPT_DIR = Path(__file__).parent.resolve()
sys.path.insert(0, str(SCRIPT_DIR))
from label_images import process

INDEX_PATH = SCRIPT_DIR.parent / "image_index.json"
BATCH = 100
CATEGORIES = ['施组', '模板', '脚手架', '深基坑', '安全', '机电', '钢筋',
              '塔吊', '混凝土', '桩基', '防水', '砌体', '绿色', '装饰装修', '其他']


def remaining_count(index, category):
    imgs = [i for i in index.get('images', []) if category in i.get('category', '')]
    return sum(1 for i in imgs if not i.get('labels'))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--sleep', type=float, default=0.6, help='请求间隔秒')
    parser.add_argument('--batch', type=int, default=BATCH, help='每批张数')
    args = parser.parse_args()

    print(f"🚀 全库图片内容识别启动（每批 {args.batch} 张，间隔 {args.sleep}s，自动续跑）")
    start = time.time()
    total_done = 0

    for cat in CATEGORIES:
        # 该分类跑完为止
        while True:
            index = json.load(open(INDEX_PATH, encoding='utf-8'))
            remain = remaining_count(index, cat)
            if remain <= 0:
                print(f"\n✅ 分类【{cat}】完成（{total_done} 张累计）")
                break
            batch = min(args.batch, remain)
            print(f"\n▶ 分类【{cat}】剩余 {remain} 张，本批 {batch} 张 ...")
            # 直接改 index 的 images（复用 process 逻辑，但 process 读的是全局 INDEX_PATH）
            before = sum(1 for i in index['images'] if i.get('labels'))
            process(index, category=cat, limit=batch, rename=True, sleep=args.sleep)
            after = json.load(open(INDEX_PATH, encoding='utf-8'))
            done_now = sum(1 for i in after['images'] if i.get('labels')) - before
            total_done += done_now
            print(f"  本批完成 {done_now} 张，累计 {total_done} 张，耗时 {time.time()-start:.0f}s")
            if done_now == 0:
                print(f"  ⚠️ 本批无进展（可能全部失败），跳过分类 {cat}")
                break

    elapsed = time.time() - start
    print(f"\n{'='*50}")
    print(f"🏁 全库识别完成: 累计 {total_done} 张，总耗时 {elapsed/60:.1f} 分钟")


if __name__ == '__main__':
    main()
