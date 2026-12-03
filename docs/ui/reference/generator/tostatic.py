import re, sys
def to_static(src, title=None):
    s = src.replace('<script src="./support.js"></script>\n', '')
    m = re.search(r'<helmet>\s*<style>(.*?)</style>\s*</helmet>', s, re.S)
    css = m.group(1) if m else ''
    s = re.sub(r'<helmet>.*?</helmet>\n?', '', s, flags=re.S)
    s = s.replace('</head>', f'<style>{css}</style>\n</head>')
    s = s.replace('<x-dc>\n', '').replace('</x-dc>\n', '')
    s = re.sub(r'<script type="text/x-dc".*?</script>\n', '', s, flags=re.S)
    return s
if __name__ == '__main__':
    for a, b in zip(sys.argv[1::2], sys.argv[2::2]):
        open(b, 'w').write(to_static(open(a).read()))
