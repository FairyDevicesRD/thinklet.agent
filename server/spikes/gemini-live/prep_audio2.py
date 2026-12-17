from common import say_pcm
for p in ["ちょっと待ってください。ストップしてください。もう話さなくて大丈夫です。"]:
    print(len(say_pcm(p,16000))*1000//32000,"ms",p)
