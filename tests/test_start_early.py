#!/usr/bin/env python3
"""
<summary>
Unit test for Start early (START-EARLY, 04/12/2026): which slots make up the
run that is pulled forward, that the first plays and the rest queue in order,
that none of them prompts or plays again at its set time, the choice offered
when something is already playing, the today only rule, clearing the queue,
the requests script.py sends the service, and the timing cases a review found.
</summary>
<remarks>
Run by build-zip.sh before anything is zipped; exits non zero when any check
fails. The Kodi stubs, the pinned clock and the recording scheduler come from
test_process_slot, which installs them on import, as test_countdown_spec does
with test_next_slot. Running times are scripted per slot id, since the stubbed
library knows none.

Usage:
    python3 tests/test_start_early.py
</remarks>
"""

import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_process_slot as T  # noqa: E402  (installs the Kodi stubs, imports the scheduler)

scheduler = T.scheduler
store = T.store
check, equal, at = T.check, T.equal, T.at

# A Wednesday, the day every slot below runs on.
DAY = (2026, 10, 14)
SELECT_ANSWER = [-1]
SELECT_ASKED = []
SELECT_HOOK = [None]


def _select(self, heading, options, **kwargs):
    """
    <summary>Stand-in for Dialog.select: record the question, give the scripted answer.</summary>
    <param name="heading">The dialog's heading.</param>
    <param name="options">The choices offered.</param>
    <param name="kwargs">Anything else Kodi's select takes, ignored.</param>
    <returns>SELECT_ANSWER[0], after calling SELECT_HOOK[0] when one is set, so a
    test can change the world while the dialog is open.</returns>
    """
    SELECT_ASKED.append((heading, list(options)))
    if SELECT_HOOK[0] is not None:
        SELECT_HOOK[0]()
    return SELECT_ANSWER[0]


T._Dialog.select = _select


def clock(hour, minute=0):
    """
    <summary>A datetime on the test day.</summary>
    <param name="hour">The hour, 0 to 23.</param>
    <param name="minute">The minute, 0 to 59.</param>
    <returns>That time on DAY.</returns>
    """
    return datetime(DAY[0], DAY[1], DAY[2], hour, minute)


def key(slot_id, hour, minute):
    """
    <summary>The occurrence key of a slot's showing on the test day.</summary>
    <param name="slot_id">The slot's id.</param>
    <param name="hour">The hour it is due.</param>
    <param name="minute">The minute it is due.</param>
    <returns>The string scheduler.occurrence_key gives for it.</returns>
    """
    return '{:04d}-{:02d}-{:02d}-{}-{:02d}{:02d}'.format(DAY[0], DAY[1], DAY[2], slot_id, hour, minute)


def save_run(*rows, **common):
    """
    <summary>Store one enabled favourite slot per (id, hour, minute) row.</summary>
    <param name="rows">(id, hour, minute) tuples.</param>
    <param name="common">Fields every slot gets, such as autoopen.</param>
    """
    slots = []
    for slot_id, hour, minute in rows:
        data = store.new_slot(favourite='Show {}'.format(slot_id), day='Wednesday')
        data.update({'id': slot_id, 'label': 'Show {}'.format(slot_id), 'hour': hour, 'minute': minute})
        data.update(common)
        slots.append(data)
    store.save_slots(slots)


def make(runtimes, playing=False):
    """
    <summary>A recording scheduler whose slots have the given running times.</summary>
    <param name="runtimes">{slot id: seconds}; a missing id is unknown, 0.</param>
    <param name="playing">Whether something is playing to begin with.</param>
    """
    sched = T.make_scheduler([('cancel', 5)])
    sched._row_runtime = lambda slot, nth, k: runtimes.get(slot.id, 0)
    sched.stopped = []
    T.PLAYING[0] = playing
    T._Addon.settings['early_run_gap'] = 15
    SELECT_HOOK[0] = None
    del SELECT_ASKED[:]
    del T.NOTIFIED[:]
    return sched


def queued(sched):
    """
    <summary>The keys waiting in the queue, in order.</summary>
    <param name="sched">The scheduler.</param>
    <returns>A list of occurrence keys.</returns>
    """
    return [k for _, k in sched.queued_next]


# --- Tests --------------------------------------------------------------------

def test_run_length():
    """<summary>early_run_length chains on scheduled times, with the gap and unknown lengths.</summary>"""
    half = 30 * 60
    short = 22 * 60
    rows = [(clock(8, 30), short), (clock(9, 0), short), (clock(9, 30), short), (clock(12, 0), short)]
    equal(scheduler.early_run_length(rows, 15), 3, 'a half hour grid of 22 minute shows is one run with a 15 minute gap')
    equal(scheduler.early_run_length(rows, 0), 1, 'and no run at all with no gap, since none overlaps')
    equal(scheduler.early_run_length(rows, 5), 1, 'an 8 minute wait is outside a 5 minute gap')
    equal(scheduler.early_run_length([(clock(8, 30), half), (clock(9, 0), half)], 0), 2,
          'due exactly as the one before ends joins with no gap')
    # A long first item pushes the second back, and the third is measured from there.
    rows = [(clock(8, 30), 60 * 60), (clock(9, 0), half), (clock(10, 10), half)]
    equal(scheduler.early_run_length(rows, 15), 3, 'the chain follows the pushed back start, 09:30 to 10:00')
    equal(scheduler.early_run_length(rows, 5), 2, 'and 10:10 is beyond 10:00 plus 5')
    rows = [(clock(8, 30), 0), (clock(8, 40), None), (clock(9, 30), short)]
    equal(scheduler.early_run_length(rows, 15), 2, 'an unknown length counts as none, so only the gap can join')
    equal(scheduler.early_run_length([], 15), 0, 'no rows, no run')
    equal(scheduler.early_run_length([(clock(8, 30), short)], 15), 1, 'one row is a run of one')


def test_start_early_plays_first_queues_rest():
    """<summary>The first slot plays now, the rest queue in order, and none comes back at its time.</summary>"""
    save_run((1, 8, 30), (2, 9, 0), (3, 9, 30), (4, 13, 0))
    sched = make({1: 1320, 2: 1320, 3: 1320, 4: 1320})
    at(clock(8, 0))
    sched._start_early(1)
    equal(sched.played, [key(1, 8, 30)], 'the chosen slot plays at once')
    equal(queued(sched), [key(2, 9, 0), key(3, 9, 30)], 'the two that follow on are queued in order')
    check(key(1, 8, 30) in sched.triggered, 'the played slot is recorded as triggered')
    check(key(4, 13, 0) not in sched.early, 'the lunchtime slot is not part of the run')
    check(any('2 more queued' in str(n) for n in T.NOTIFIED), 'the toast says how many were queued')

    # Their own times arrive while the first is still playing: nothing happens.
    for hour, minute in ((8, 26), (8, 30), (8, 56), (9, 0), (9, 1), (9, 26), (9, 31)):
        at(clock(hour, minute))
        sched._tick()
    equal(sched.banners, [], 'no banner for any slot of the run at its set time')
    equal(sched.played, [key(1, 8, 30)], 'and nothing plays over the first')

    sched._on_playback_ended()
    equal(sched.played, [key(1, 8, 30), key(2, 9, 0)], 'the second plays when the first ends')
    sched._on_playback_ended()
    equal(sched.played[-1], key(3, 9, 30), 'then the third')
    equal(queued(sched), [], 'and the queue is empty')
    T.PLAYING[0] = False
    at(clock(9, 40))
    sched._tick()
    equal(sched.banners, [], 'the slots that were played early stay quiet afterwards')

    # The slot outside the run still prompts as normal.
    at(clock(12, 56))
    sched._tick()
    equal([k for k, _ in sched.banners], [key(4, 13, 0)], 'the lunchtime slot gets its banner as usual')


def test_autoopen_waits_in_queue():
    """<summary>An auto play slot queued early does not cut in at its set time.</summary>"""
    save_run((1, 8, 30), (2, 9, 0), autoopen=True)
    sched = make({1: 1800, 2: 1800})
    at(clock(8, 0))
    sched._start_early(1)
    at(clock(9, 0, ))
    sched._tick()
    equal(sched.played, [key(1, 8, 30)], 'the auto play slot does not start over the first at 09:00')
    equal(queued(sched), [key(2, 9, 0)], 'it is still waiting its turn')
    sched._on_playback_ended()
    equal(sched.played, [key(1, 8, 30), key(2, 9, 0)], 'and plays once, from the queue')
    at(clock(9, 1))
    sched._tick()
    equal(len(sched.played), 2, 'not a second time on the next tick')
    T.PLAYING[0] = False


def test_next_slot_when_no_id():
    """<summary>With no slot id the run starts from whichever slot is due next today.</summary>"""
    save_run((1, 8, 30), (2, 9, 0), (3, 7, 0))
    sched = make({1: 1800, 2: 1800, 3: 1800})
    at(clock(8, 0))  # the 07:00 slot is within the catch-up window, so it is next
    sched._start_early(0)
    equal(sched.played, [key(3, 7, 0)], 'the earliest occurrence still live today is the one started')
    T.PLAYING[0] = False

    sched = make({1: 1800, 2: 1800, 3: 1800})
    sched.triggered[key(3, 7, 0)] = True
    sched._start_early(0)
    equal(sched.played, [key(1, 8, 30)], 'one already dealt with is passed over')
    equal(queued(sched), [key(2, 9, 0)], 'and the run follows from the one started')
    T.PLAYING[0] = False


def test_today_only():
    """<summary>A slot with nothing due today is not started, and says so.</summary>"""
    save_run((1, 8, 30))
    sched = make({1: 1800})
    at(datetime(2026, 10, 13, 20, 0))  # the Tuesday before
    sched._start_early(1)
    equal(sched.played, [], 'nothing plays the day before')
    equal(sched.triggered, {}, 'and tomorrow\'s occurrence is not consumed')
    check(any('nothing due today' in str(n) for n in T.NOTIFIED), 'the toast explains why')

    sched = make({1: 1800})
    at(clock(8, 0))
    sched._start_early(9)
    equal(sched.played, [], 'an unknown slot id starts nothing')
    check(any('nothing due today' in str(n) for n in T.NOTIFIED), 'and says so too')


def test_while_playing():
    """<summary>With something playing: asked, Play now stops it without firing the queue, Queue next goes behind.</summary>"""
    save_run((1, 8, 30), (2, 9, 0))
    earlier = scheduler.Slot(dict(store.new_slot(favourite='E'), id=7, label='Earlier'))

    # Backing out of the question changes nothing.
    sched = make({1: 1800, 2: 1800}, playing=True)
    at(clock(8, 0))
    SELECT_ANSWER[0] = -1
    sched._start_early(1)
    equal(len(SELECT_ASKED), 1, 'the choice is offered when something is playing')
    equal((sched.played, queued(sched), sched.early), ([], [], {}), 'backing out changes nothing')

    # Queue next: the whole run goes behind what is playing, first slot included.
    sched = make({1: 1800, 2: 1800}, playing=True)
    SELECT_ANSWER[0] = 1
    sched._start_early(1)
    equal(sched.played, [], 'nothing plays yet')
    equal(queued(sched), [key(1, 8, 30), key(2, 9, 0)], 'both are queued in order')
    at(clock(8, 26))
    sched._tick()
    equal(sched.banners, [], 'the queued first slot gets no banner in its warning window')
    sched._on_playback_ended()
    equal(sched.played, [key(1, 8, 30)], 'it plays when the current item ends')

    # Play now: the stop Engage issues must not fire a slot already in the queue.
    sched = make({1: 1800, 2: 1800}, playing=True)
    sched.queued_next.append((earlier, 'kE'))
    T._Player.on_stop = sched._on_playback_ended
    try:
        sched._start_early(1, 'play')
    finally:
        T._Player.on_stop = None
    equal(len(SELECT_ASKED), 0, 'a mode given in advance asks nothing')
    equal(sched.played, [key(1, 8, 30)], 'only the chosen slot plays')
    equal(queued(sched), ['kE', key(2, 9, 0)], 'the earlier queued slot keeps its place, the run joins the back')
    equal(sched._stopping_on_purpose, False, 'the flag is lowered again')

    # Queue mode with nothing playing just plays.
    sched = make({1: 1800, 2: 1800})
    sched._start_early(1, 'queue')
    equal(sched.played, [key(1, 8, 30)], 'queue with nothing playing starts the first slot')
    T.PLAYING[0] = False


def test_clear_queue():
    """<summary>Clearing the queue gives up every waiting slot for today and leaves playback alone.</summary>"""
    save_run((1, 8, 30), (2, 9, 0), (3, 9, 30))
    sched = make({1: 1800, 2: 1800, 3: 1800})
    at(clock(8, 0))
    sched._start_early(1)
    sched._clear_queue()
    equal(queued(sched), [], 'the queue is empty')
    equal(sched.early, {}, 'nothing is left marked as queued early')
    check(key(2, 9, 0) in sched.cancelled and key(3, 9, 30) in sched.cancelled,
          'the slots that were waiting are cancelled for today')
    equal(T.PLAYING[0], True, 'what is playing carries on')
    sched._on_playback_ended()
    equal(sched.played, [key(1, 8, 30)], 'nothing follows when it ends')
    T.PLAYING[0] = False
    for hour, minute in ((8, 56), (9, 0), (9, 30)):
        at(clock(hour, minute))
        sched._tick()
    equal(sched.banners, [], 'and the cleared slots do not prompt at their set times')
    del T.NOTIFIED[:]
    sched._clear_queue()
    check(any('Nothing is queued' in str(n) for n in T.NOTIFIED), 'clearing an empty queue says so')


def test_queue_skips_dealt_with():
    """<summary>A queued occurrence that a banner played or cancelled meanwhile is not played again.</summary>"""
    save_run((1, 8, 30), (2, 9, 0), (3, 9, 30))
    sched = make({1: 1800, 2: 1800, 3: 1800})
    at(clock(8, 0))
    sched._start_early(1)
    sched.triggered[key(2, 9, 0)] = True
    sched._on_playback_ended()
    equal(sched.played, [key(1, 8, 30), key(3, 9, 30)], 'the one already played is skipped for the next')
    T.PLAYING[0] = False


def test_requests():
    """<summary>The script's requests reach the scheduler with the slot id and mode intact.</summary>"""
    sent = []
    real = T.xbmc.executeJSONRPC

    def rpc(request):
        """
        <summary>Record a JSON-RPC request and accept it.</summary>
        <param name="request">The request as JSON text.</param>
        <returns>An OK reply as JSON text.</returns>
        """
        sent.append(json.loads(request))
        return json.dumps({'result': 'OK'})

    T.xbmc.executeJSONRPC = rpc
    try:
        check(store.request_start_early(3, 'queue'), 'the start early request reports as sent')
        check(store.request_clear_queue(), 'so does the clear queue request')
    finally:
        T.xbmc.executeJSONRPC = real
    equal([r['method'] for r in sent], ['JSONRPC.NotifyAll', 'JSONRPC.NotifyAll'], 'both go through JSONRPC.NotifyAll')
    equal(sent[0]['params'], {'sender': 'service.engage', 'message': 'start_early',
                              'data': {'slot': 3, 'mode': 'queue'}}, 'the start early payload')
    equal(sent[1]['params']['message'], 'clear_queue', 'the clear queue message')

    sched = make({})
    calls = []
    sched._start_early = lambda slot_id=0, mode='': calls.append((slot_id, mode))
    sched._early_request(json.dumps({'slot': 3, 'mode': 'queue'}))
    sched._early_request(json.dumps(json.dumps({'slot': 4, 'mode': ''})))
    sched._early_request('not json')
    sched._early_request('')
    equal(calls, [(3, 'queue'), (4, ''), (0, ''), (0, '')],
          'a payload is read plain or wrapped, and an unreadable one starts what is next')


def test_defect_fixes():
    """
    <summary>
    The cases a review broke on 04/12/2026: a repeated request, playback ending
    while the choice is open, a first slot that fails or has nothing to play, and
    a tick landing while a slot is being started.
    </summary>
    """
    save_run((1, 8, 30), (2, 9, 0), (3, 9, 30), (4, 13, 0))
    times = {1: 1320, 2: 1320, 3: 1320, 4: 1320}

    def recorder(sched, result=None, during=None):
        """
        <summary>Replace a scheduler's play with one that records what it finds.</summary>
        <param name="sched">The scheduler.</param>
        <param name="result">{key: what the play returns, or an Exception to raise}.</param>
        <param name="during">Called with the key while the play is under way.</param>
        """
        sched.seen = []

        def play(slot, k=None):
            """<summary>Record the play and whether its key was already in triggered.</summary>"""
            sched.seen.append((k, k in sched.triggered))
            if during is not None:
                during(k)
            outcome = (result or {}).get(k)
            if isinstance(outcome, Exception):
                raise outcome
            if outcome is not False:
                T.PLAYING[0] = True
            sched.played.append(k)
            return outcome

        sched._play_slot = play

    # A second request while the first is still at work is dropped.
    sched = make(times)
    at(clock(8, 0))
    recorder(sched, during=lambda k: sched._start_early(1) if k == key(1, 8, 30) else None)
    sched._start_early(1)
    equal(sched.played, [key(1, 8, 30)], 'a request arriving mid start does not play the slot again')
    equal(queued(sched), [key(2, 9, 0), key(3, 9, 30)], 'and the run is queued once')
    equal(sched.seen[0], (key(1, 8, 30), True), 'the first slot is in triggered before it is played')
    T.PLAYING[0] = False

    # A repeated key press just afterwards does not start the slot after the run.
    sched = make(times)
    sched._early_request(json.dumps({'slot': 0, 'mode': ''}))
    sched._early_request(json.dumps({'slot': 0, 'mode': 'play'}))
    equal(sched.played, [key(1, 8, 30)], 'a second request within the repeat window is ignored')
    sched._early_done -= scheduler.EARLY_REPEAT_SECONDS + 1
    sched._on_playback_ended()
    sched._on_playback_ended()
    sched._early_request(json.dumps({'slot': 0, 'mode': 'play'}))
    equal(sched.played[-1], key(4, 13, 0), 'a later request is acted on as usual')
    T.PLAYING[0] = False

    # What was playing ends while the Play now or Queue choice is open.
    sched = make(times, playing=True)
    SELECT_ANSWER[0] = 1

    def ends():
        """<summary>The current item finishes while the dialog is up.</summary>"""
        T.PLAYING[0] = False

    SELECT_HOOK[0] = ends
    sched._start_early(1)
    equal(sched.played, [key(1, 8, 30)], 'a run queued behind something that has ended starts at once')
    equal(queued(sched), [key(2, 9, 0), key(3, 9, 30)], 'with the rest still queued behind it')
    T.PLAYING[0] = False

    # PLAY-FAILED, 04/12/2026: the first slot raises while being played, so the
    # whole request is undone rather than handed to the next slot.
    sched = make(times)
    recorder(sched, result={key(1, 8, 30): RuntimeError('library went away')})
    sched._start_early(1)
    equal(sched.played, [], 'a first slot that raises starts nothing else')
    equal(queued(sched), [], 'and queues nothing behind it')
    check(key(1, 8, 30) not in sched.triggered, 'the failed slot is not recorded as played')
    T.PLAYING[0] = False

    # The first slot, and then a queued one, has nothing left to play.
    sched = make(times)
    recorder(sched, result={key(1, 8, 30): False, key(2, 9, 0): False})
    sched._start_early(1)
    equal(sched.played, [key(1, 8, 30), key(2, 9, 0), key(3, 9, 30)],
          'slots with nothing to play are passed over until one starts')
    equal(T.PLAYING[0], True, 'and the third is playing')
    equal(queued(sched), [], 'with nothing stranded in the queue')
    T.PLAYING[0] = False

    # A tick landing while a queued slot is being started finds it accounted for.
    sched = make(times)
    sched._start_early(1)
    at(clock(9, 1))
    recorder(sched, during=lambda k: sched._tick())
    sched._on_playback_ended()
    equal(sched.banners, [], 'no banner opens for a slot the queue is in the middle of starting')
    equal(sched.played, [key(1, 8, 30), key(2, 9, 0)], 'and it plays once')
    T.PLAYING[0] = False

    # A slot that is switched off says so.
    save_run((1, 8, 30), enabled=False)
    sched = make(times)
    at(clock(8, 0))
    sched._start_early(1)
    check(any('switched off' in str(n) for n in T.NOTIFIED), 'a disabled slot is named as a possible reason')


def test_play_failed():
    """
    <summary>
    PLAY-FAILED, 04/12/2026: a first slot whose favourite is missing undoes Start
    early, stays on Coming up and still prompts at its set time; a second press
    while today's run is queued says it is queued; a queued slot that fails hands
    over to the next.
    </summary>
    """
    save_run((1, 8, 30), (2, 9, 0), (3, 9, 30))
    times = {1: 1320, 2: 1320, 3: 1320}

    # The favourite is missing: _play_slot reports PLAY_FAILED.
    sched = make(times)
    at(clock(8, 0))
    sched.queued_next.append((scheduler.Slot(dict(store.new_slot(favourite='Older', day='Wednesday'),
                                                   id=9, label='Older', hour=7, minute=0)),
                              key(9, 7, 0)))

    def fails(slot, k=None):
        """<summary>A favourite slot whose favourite has gone.</summary>"""
        sched.played.append(k)
        return scheduler.PLAY_FAILED

    sched._play_slot = fails
    sched._start_early(1)
    equal(sched.played, [key(1, 8, 30)], 'the failed slot is tried once')
    check(key(1, 8, 30) not in sched.triggered, 'it is not recorded as played')
    equal(queued(sched), [key(9, 7, 0)], 'what this request queued is taken out, what was there before stays')
    equal(sched.early, {}, 'and nothing is left marked as started early')
    check(any('Could not start Show 1 early' in str(n) for n in T.NOTIFIED), 'the toast says it could not start')
    rows = [k for slot in sched._reload_slots() for _due, k in sched._occurrences(slot, clock(8, 0))]
    check(key(1, 8, 30) in rows, 'the slot is still on Coming up')
    sched._play_slot = lambda slot, k=None: sched.played.append(k)
    sched.queued_next = []
    at(clock(8, 30))
    sched._tick()
    check(any(b[0] == key(1, 8, 30) for b in sched.banners), 'and it still prompts at its set time')
    T.PLAYING[0] = False

    # A second press while the rest of today is queued says so.
    sched = make(times)
    at(clock(8, 0))
    sched._start_early(1)
    del T.NOTIFIED[:]
    sched._start_early(0)
    check(any('2 slots are already queued' in str(n) for n in T.NOTIFIED),
          'a press with today already queued names the queue, not nothing due')
    check(not any('Nothing is due today' in str(n) for n in T.NOTIFIED), 'and does not say nothing is due')
    T.PLAYING[0] = False

    # A queued slot that fails hands over to the one behind it.
    sched = make(times)
    at(clock(8, 0))
    sched._start_early(1)
    played = []

    def second_fails(slot, k=None):
        """<summary>The second slot's favourite has gone; the third plays.</summary>"""
        played.append(k)
        if k == key(2, 9, 0):
            return scheduler.PLAY_FAILED
        T.PLAYING[0] = True
        return True

    sched._play_slot = second_fails
    T.PLAYING[0] = False
    sched._on_playback_ended()
    equal(played, [key(2, 9, 0), key(3, 9, 30)], 'a queued slot that fails passes to the next')
    equal(queued(sched), [], 'with nothing stranded')
    T.PLAYING[0] = False


def test_play_slot_reports_missing_favourite():
    """
    <summary>
    PLAY-FAILED, 04/12/2026: the real _play_slot returns PLAY_FAILED when no
    episode is found and the favourite cannot be opened, True when it can.
    </summary>
    """
    save_run((1, 8, 30))
    sched = scheduler.EngageScheduler()
    slot = sched._reload_slots()[0]
    sched._resolve_episode_info = lambda s: None
    sched._activate_favourite = lambda name: False
    equal(sched._play_slot(slot, key(1, 8, 30)), scheduler.PLAY_FAILED, 'a missing favourite is a failure')
    sched._activate_favourite = lambda name: True
    equal(sched._play_slot(slot, key(1, 8, 30)), True, 'an opened favourite is not')


def test_library_fallback():
    """
    <summary>
    FAV-FALLBACK, 04/12/2026: a favourite slot whose favourite is missing finds its
    show in the library by exact title, never by a near one, and a tie is refused.
    </summary>
    """
    real = T.xbmc.executeJSONRPC
    library = {'shows': []}
    asked = []

    def rpc(request):
        """<summary>A library with library['shows'] and no favourites.</summary>"""
        req = json.loads(request)
        method = req['method']
        if method == 'Favourites.GetFavourites':
            return json.dumps({'result': {'favourites': []}})
        if method == 'VideoLibrary.GetTVShows':
            asked.append(req['params']['filter']['value'])
            return json.dumps({'result': {'tvshows': library['shows']}})
        if method == 'VideoLibrary.GetEpisodes':
            return json.dumps({'result': {'episodes': [
                {'episodeid': 100 + req['params']['tvshowid'], 'season': 1, 'episode': 1, 'title': 'Pilot'}]}})
        return json.dumps({'result': {}})

    T.xbmc.executeJSONRPC = rpc
    try:
        data = dict(store.new_slot(favourite='The Simpsons', day='Wednesday'),
                    id=1, label='Simpsons at six', hour=18, minute=0)
        slot = scheduler.Slot(data)
        sched = scheduler.EngageScheduler()

        library['shows'] = [{'tvshowid': 7, 'title': 'the simpsons '}]
        episode = sched._resolve_episode_info(slot)
        equal(episode and episode['episodeid'], 107, 'the show is found by the favourite name, case aside')
        equal(asked[0], 'The Simpsons', 'asked for by the favourite name first')

        library['shows'] = [{'tvshowid': 8, 'title': 'The Simpsons Movie'}]
        equal(sched._resolve_episode_info(slot), None, 'a title that only starts the same is not taken')

        library['shows'] = [{'tvshowid': 7, 'title': 'The Simpsons'}, {'tvshowid': 9, 'title': 'The Simpsons'}]
        equal(sched._resolve_episode_info(slot), None, 'two shows of that title are not chosen between')

        library['shows'] = []
        del asked[:]
        equal(sched._resolve_episode_info(slot), None, 'no show, no episode')
        equal(asked, ['The Simpsons', 'Simpsons at six'], 'the slot label is tried after the favourite name')
    finally:
        T.xbmc.executeJSONRPC = real


def main():
    """<summary>Run every test and exit non zero if any check failed.</summary>"""
    for test in (test_run_length, test_start_early_plays_first_queues_rest,
                 test_autoopen_waits_in_queue, test_next_slot_when_no_id, test_today_only,
                 test_while_playing, test_clear_queue, test_queue_skips_dealt_with,
                 test_requests, test_defect_fixes, test_play_failed,
                 test_play_slot_reports_missing_favourite, test_library_fallback):
        print('running {}'.format(test.__name__))
        try:
            test()
        finally:
            scheduler.datetime = datetime
            T.PLAYING[0] = False
    if T.FAILURES:
        print('{} check(s) failed'.format(len(T.FAILURES)))
        return 1
    print('test_start_early: all checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
