/**
 * 有状态的 UTF-8 字节流解码器（纯 TypeScript 实现，不依赖宿主 TextDecoder）
 * 专门解决小程序 wx.request(enableChunked: true) 在 ArrayBuffer 分片边界
 * 截断 2/3/4 字节中文或 Emoji 导致的乱码问题。
 */
export class StatefulUtf8Decoder {
  private pending: number[] = [];

  public decode(input: ArrayBuffer | Uint8Array): string {
    const incoming = input instanceof Uint8Array ? input : new Uint8Array(input);
    if (incoming.length === 0) {
      return '';
    }

    let bytes: Uint8Array;
    if (this.pending.length > 0) {
      bytes = new Uint8Array(this.pending.length + incoming.length);
      bytes.set(this.pending, 0);
      bytes.set(incoming, this.pending.length);
      this.pending = [];
    } else {
      bytes = incoming;
    }

    const out: string[] = [];
    let i = 0;
    const len = bytes.length;

    while (i < len) {
      const b0 = bytes[i];

      // 1-byte ASCII: 0xxxxxxx
      if (b0 <= 0x7f) {
        out.push(String.fromCharCode(b0));
        i += 1;
        continue;
      }

      // 2-byte sequence: 110xxxxx 10xxxxxx (0xC2..0xDF)
      if (b0 >= 0xc2 && b0 <= 0xdf) {
        if (i + 1 >= len) {
          this.pending = [b0];
          break;
        }
        const b1 = bytes[i + 1];
        if ((b1 & 0xc0) !== 0x80) {
          out.push('\uFFFD');
          i += 1;
          continue;
        }
        const codePoint = ((b0 & 0x1f) << 6) | (b1 & 0x3f);
        out.push(String.fromCharCode(codePoint));
        i += 2;
        continue;
      }

      // 3-byte sequence: 1110xxxx 10xxxxxx 10xxxxxx (0xE0..0xEF)
      if (b0 >= 0xe0 && b0 <= 0xef) {
        if (i + 2 >= len) {
          this.pending = Array.from(bytes.slice(i));
          break;
        }
        const b1 = bytes[i + 1];
        const b2 = bytes[i + 2];
        const valid =
          (b1 & 0xc0) === 0x80 &&
          (b2 & 0xc0) === 0x80 &&
          !(b0 === 0xe0 && b1 < 0xa0) &&
          !(b0 === 0xed && b1 >= 0xa0);
        if (!valid) {
          out.push('\uFFFD');
          i += 1;
          continue;
        }
        const codePoint =
          ((b0 & 0x0f) << 12) | ((b1 & 0x3f) << 6) | (b2 & 0x3f);
        out.push(String.fromCharCode(codePoint));
        i += 3;
        continue;
      }

      // 4-byte sequence: 11110xxx 10xxxxxx 10xxxxxx 10xxxxxx (0xF0..0xF4)
      if (b0 >= 0xf0 && b0 <= 0xf4) {
        if (i + 3 >= len) {
          this.pending = Array.from(bytes.slice(i));
          break;
        }
        const b1 = bytes[i + 1];
        const b2 = bytes[i + 2];
        const b3 = bytes[i + 3];
        const valid =
          (b1 & 0xc0) === 0x80 &&
          (b2 & 0xc0) === 0x80 &&
          (b3 & 0xc0) === 0x80 &&
          !(b0 === 0xf0 && b1 < 0x90) &&
          !(b0 === 0xf4 && b1 >= 0x90);
        if (!valid) {
          out.push('\uFFFD');
          i += 1;
          continue;
        }
        const codePoint =
          ((b0 & 0x07) << 18) |
          ((b1 & 0x3f) << 12) |
          ((b2 & 0x3f) << 6) |
          (b3 & 0x3f);
        const offset = codePoint - 0x10000;
        out.push(
          String.fromCharCode(0xd800 + (offset >> 10), 0xdc00 + (offset & 0x3ff))
        );
        i += 4;
        continue;
      }

      // Invalid leading byte
      out.push('\uFFFD');
      i += 1;
    }

    return out.join('');
  }

  public flush(): string {
    if (this.pending.length === 0) {
      return '';
    }
    this.pending = [];
    return '\uFFFD';
  }

  public reset(): void {
    this.pending = [];
  }
}

export function decodeUtf8Bytes(input: ArrayBuffer | Uint8Array): string {
  const decoder = new StatefulUtf8Decoder();
  return decoder.decode(input) + decoder.flush();
}
