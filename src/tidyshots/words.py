"""A short list of everyday English words.

A heading is copied into a file name only when every word in it is on this
list. People's names, product codes, passwords and anything else unusual are
therefore left out without having to be recognised. Words about health, money
and sign-in details are deliberately not on the list.
"""

from __future__ import annotations

import re

_WORDS = """
a about above across after again against ago ahead all almost alone along already also although
always am among an and another any anyone anything anywhere are around as at away back be became
because become been before behind being below beside best better between beyond both but by can
cannot could did do does doing done down during each either else enough even ever every everyone
everything everywhere except few first for from further get gets getting give given go goes going
gone got had has have having he her here hers him his how however i if in inside instead into is
it its itself just keep kept last later least less let like likely little long made make makes
making many may me might mine more most much must my near nearly need never new next no none nor
not nothing now of off often on once one only onto or other others our ours out outside over own
per perhaps please quite rather really same several shall she should since so some someone
something sometimes soon still such than that the their theirs them then there these they this
those though through to today together tomorrow tonight too toward under until up upon us very was
we well were what when where whether which while who whose why will with within without would yes
yesterday yet you your yours

zero two three four five six seven eight nine ten eleven twelve twenty thirty forty fifty hundred
thousand million second third fourth fifth half quarter double single pair dozen couple number
count total part whole piece bit lot plenty

monday tuesday wednesday thursday friday saturday sunday january february march april june july
august september october november december day week weekend weekday month year decade century
morning afternoon evening night midnight noon hour minute moment time date daily weekly monthly
yearly annual season spring summer autumn fall winter early late recent current previous upcoming
past future present now then schedule calendar timetable agenda deadline

add allow answer appear apply arrive ask attach avoid begin believe belong book borrow break bring
build buy call cancel carry catch change charge check choose clean clear click close collect come
compare complete confirm connect consider contain continue control cook copy correct cover create
cut decide delete deliver describe design develop discover discuss download draw dress drink drive
drop eat edit enable end enjoy enter exit expect explain explore export fail feel fill filter find
finish fit fix fly follow forget format forward gather grow guess guide handle hang happen hear
help hide hold import improve include increase install invite join jump know land launch lead
learn leave lend lift link listen live load lock look lose love manage match mean measure meet
mention merge miss mix move name notice offer open order organize pack paint pass paste pause pick
place plan play point post practice prepare press prevent print produce protect provide publish
pull push put raise reach read receive record reduce refresh register release remember remove
rename rent repair repeat replace reply report request require reserve reset rest restart restore
return review ride ring rise run save say scan search see seem select sell send serve set share
ship shop show shut sign sing sit skip sleep sort speak spend stand start stay step stop store
study submit suggest support swim switch sync take talk teach tell test thank think throw touch
track train translate travel try turn type understand undo update upgrade upload use visit wait
wake walk want wash watch wear win wish work write zoom

able active actual available average bad basic beautiful big black blank blue bold bright broken
brown busy calm cheap clean clear clever close cold common cool correct crazy custom daily dark
dear deep different difficult digital direct dry due easy empty entire equal exact excellent extra
fair famous fast favorite final fine flat free fresh friendly front full funny general gentle
giant glad global gold good great green grey gray happy hard heavy helpful high hot huge important
internal international large left light local loud low lucky main major minor missing modern
narrow natural nearby neat nice normal official old online open orange original perfect pink
plain popular possible pretty private public purple quick quiet rare raw ready real red regular
remote rich right rough round safe short shy silver similar simple slow small smart smooth soft
solid sorry special square standard still straight strange strong sudden sure sweet tall thick
thin tiny top true typical unknown unusual useful usual various warm weak welcome wet white wide
wild wrong yellow young

account action activity address adventure advice age air airport album alert animal apartment app
apple application area arrival article artist assistant audio author autumn baby background bag
bake bakery ball banana band bar base basket battery beach bean bear bed bedroom beer bell bench
bicycle bike bird birthday blog board boat body bottle bottom box boy branch bread breakfast
bridge brother browser bucket budget bug building bus business butter button cable cafe cake
camera camp camping candle candy cap car card care carpet cart case castle cat ceiling cell center
centre chair chance channel chapter chart chat cheese chicken child children chocolate choice
church cinema circle city class classroom clock cloud club coach coast coat coffee collection
college color colour column comment community company computer concert conference contact content
contest cookie copy corner cost country course cover cream crew crowd cup customer dance data
daughter deal degree delivery department departure desk desktop dessert detail device diagram
dinner direction discount dish display distance document dog door draft drawing dream drink
driver earth east edge editor education egg elevator email engine engineer entrance entry
environment episode equipment error event example exercise exhibition experience eye face fact
factory family fan farm farmer father feature feedback festival field file film finger fire fish
flag flight floor flour flower folder food foot football forest fork form forum frame friend
fruit fun furniture gallery game garage garden gate gift girl glass goal grass ground group guest
guitar hair hall hand hat head headline heart heat height highlight highway hike hiking hill
history hobby holiday home homepage homework horse host hotel house idea image index information
ingredient ink island issue item jacket job journey juice kid kitchen knife lake lamp language
laptop laundry law layout leaf lecture lemon lesson letter level library life line list living
lobby location logo lunch machine magazine mail map market meal meat meeting member memory menu
message metal method middle mile milk mirror mobile model moon mountain mouse movie museum music
nature neighbor network news newspaper north note notebook notes notification novel object ocean
office oil onion option orchestra page painting pan paper parent park parking party path pattern
pen pencil people pepper performance person pet phone photo picture pizza plane planet plant
plate platform player playlist pocket podcast poem poetry pool position poster potato practice
preview price printer problem product profile program project purpose puzzle quality question
queue quiz race radio rain range rate reader reading reason recipe region reminder research
restaurant rice river road rock roof room route rule salad sale salt sample sand sandwich school
science screen screenshot sea seat section service session setting settings shape sheet shelf
shirt shoe shopping shoulder shower side sidebar signal site size sky slide snack snow soap
soccer society sofa software soil son song sound soup source south space speaker speed spoon
sport stage stair star station step stone storm story stream street student studio style subject
sugar suggestion summary sun supper surface system table tablet task taste tea teacher team
technology television temperature tennis text theater theatre theme thing thought thread ticket
tip title tomato tool topic tour tower town toy traffic trail train tree trip truck tutorial
umbrella uncle unit universe university user vacation valley value vegetable vehicle version
video view village visitor voice volume wall water wave way weather website wedding west wheel
wind window wine wood word workshop world writer yard zone

highlights overview introduction getting started welcome guide tips tricks basics essentials
update updates changes improvements features roadmap goals ideas plans tasks reminders drafts
bookmarks downloads favorites history library trending popular latest newest featured recommended
explore discover browse search page found unavailable offline loading failed failure
crashed unexpectedly quit problem wrong went oops try later again reached restart needs something
connection internet server response timeout denied unable invalid unsupported expired warning
notice attention success successful complete completed finished done saved sent delivered
coming soon thanks thank congratulations hello goodbye happy birthday new year good luck

python octopus bread banana recipe weather forecast sunny cloudy rainy windy snowy storm degrees
tutorial lesson chapter episode season series volume issue edition part review reviews rating
movies films shows songs albums artists books games photos videos pictures images files folders
pages posts comments replies likes followers friends groups events tickets seats rows gates
quarterly report monthly weekly newsletter announcement meeting minutes agenda summary proposal
presentation slides outline draft final version notes memo handbook manual instructions
terminal console editor compiler function variable keyword yield loop array string integer
"""

COMMON = frozenset(_WORDS.split())

_ENDINGS = ("'s", "s", "es", "ed", "d", "ing", "ly", "er", "est")


def is_common(word: str) -> bool:
    """True for an everyday word, in any capitalisation, with a plain ending."""
    w = word.lower().replace("\u2019", "'")
    if not re.fullmatch(r"[a-z]+(?:'[a-z]{1,2})?", w):
        return False
    if w in COMMON:
        return True
    if w.endswith(("n't", "'re", "'ve", "'ll")):
        return w.split("'")[0].rstrip("n") in COMMON or w.split("'")[0] in COMMON
    for end in _ENDINGS:
        if w.endswith(end) and len(w) - len(end) >= 3:
            stem = w[: -len(end)]
            if stem in COMMON or stem + "e" in COMMON:
                return True
            if end == "es" and stem.endswith("i") and stem[:-1] + "y" in COMMON:
                return True
            if len(stem) > 3 and stem[-1] == stem[-2] and stem[:-1] in COMMON:
                return True
    return False
