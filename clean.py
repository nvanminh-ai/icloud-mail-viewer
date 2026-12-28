from html.parser import HTMLParser

class PlainText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.out=[]
        self.skip=0

    def handle_starttag(self,tag,attrs):
        if tag in ('style','script','head'):
            self.skip+=1
        if tag in ('br','p','div','tr','li'):
            self.out.append('\n')

    def handle_endtag(self,tag):
        if tag in ('style','script','head'):
            self.skip=max(0,self.skip-1)

    def handle_data(self,data):
        if not self.skip:
            self.out.append(data)

def plain(html):
    parser=PlainText()
    parser.feed(html)
    return ''.join(parser.out).strip()
