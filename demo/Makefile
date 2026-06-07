TAPES := hero.tape slash.tape chat.tape autopilot.tape
GIFS  := $(TAPES:.tape=.gif)
DOCS  := ../docs/img

.PHONY: all clean publish

all: $(GIFS)

%.gif: %.tape
	vhs $<

publish: all
	mkdir -p $(DOCS)
	cp -f $(GIFS) $(DOCS)/

clean:
	rm -f $(GIFS)
