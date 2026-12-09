#!/usr/bin/env python3
"""
<summary>
Spec test for the favourite show fix: a favourite slot names a Kodi favourite
whose path is videodb://tvshows/titles/N/, and N is only trusted when the show
the library holds under N carries the favourite's own title, the slot's
favourite name or the slot's label. Otherwise the show is found by exact title,
and N stays in use when no single show has that title.
</summary>
<remarks>
Written from the spec alone, through EngageScheduler._resolve_episode_info(slot)
and the shared helper EngageScheduler._favourite_tvshowid(slot, fav). The stubbed
JSON-RPC answers per method and per tvshowid, and records which tvshowid
VideoLibrary.GetEpisodes was asked for. Kodi stubs come from test_process_slot,
which installs them on import. Run by hand or by build-zip.sh; exits non zero on
any failure.

Usage:
    python3 tests/test_favourite_show.py
</remarks>
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_process_slot as T  # noqa: E402  (installs the Kodi stubs, imports the scheduler)

scheduler = T.scheduler
store = T.store
equal, check = T.equal, T.check

FAV_NAME = 'The Simpsons'
LABEL = 'Simpsons at six'
MOVED = 7      # the number the favourite still carries
REAL = 3       # where the show really lives now


class World:
    """
    <summary>The scripted library and favourites the stubbed JSON-RPC answers from.</summary>
    <remarks>shows maps tvshowid to title; details_fail makes GetTVShowDetails error;
    lookup_override, when not None, is the list of tvshows GetTVShows returns whatever
    the filter says; episode_asked records each tvshowid GetEpisodes was asked for.</remarks>
    """

    def __init__(self, shows, fav):
        """
        <summary>Build a world.</summary>
        <param name="shows">{tvshowid: title}, as a list of (id, title) pairs so titles may repeat.</param>
        <param name="fav">The favourite dict Favourites.GetFavourites returns.</param>
        """
        self.shows = list(shows)
        self.fav = fav
        self.details_fail = False
        self.lookup_override = None
        self.episode_asked = []

    def rpc(self, request):
        """
        <summary>Answer one JSON-RPC request per method and per tvshowid.</summary>
        <param name="request">The JSON request string.</param>
        <returns>The JSON response string.</returns>
        """
        req = json.loads(request)
        method, params = req['method'], req.get('params', {})
        if method == 'Favourites.GetFavourites':
            return json.dumps({'result': {'favourites': [self.fav]}})
        if method == 'VideoLibrary.GetTVShowDetails':
            title = dict(self.shows).get(params.get('tvshowid'))
            if self.details_fail or title is None:
                return json.dumps({'error': {'code': -32602, 'message': 'Invalid params.'}})
            return json.dumps({'result': {'tvshowdetails': {'tvshowid': params['tvshowid'], 'title': title}}})
        if method == 'VideoLibrary.GetTVShows':
            if self.lookup_override is not None:
                found = self.lookup_override
            else:
                wanted = str(params.get('filter', {}).get('value', '')).strip().lower()
                found = [{'tvshowid': i, 'title': t} for i, t in self.shows if t.strip().lower() == wanted]
            return json.dumps({'result': {'tvshows': found}})
        if method == 'VideoLibrary.GetEpisodes':
            self.episode_asked.append(params['tvshowid'])
            return json.dumps({'result': {'episodes': [
                {'episodeid': 1000 + params['tvshowid'], 'season': 1, 'episode': 1, 'title': 'Pilot'}]}})
        return json.dumps({'result': {}})


def tv_fav(number=MOVED, title=FAV_NAME, where='windowparameter'):
    """
    <summary>A favourite pointing at a library TV show.</summary>
    <param name="number">The show number in the path.</param>
    <param name="title">The favourite's own title.</param>
    <param name="where">'windowparameter' or 'path', the field that carries the videodb path.</param>
    <returns>A favourite dict as Favourites.GetFavourites gives it.</returns>
    """
    url = 'videodb://tvshows/titles/{}/'.format(number)
    fav = {'title': title, 'type': 'window', 'window': 'videos', 'windowparameter': '', 'path': ''}
    fav[where] = url
    return fav


def make_slot(favourite=FAV_NAME, label=LABEL):
    """
    <summary>A favourite slot.</summary>
    <param name="favourite">The slot's favourite name.</param>
    <param name="label">The slot's label.</param>
    <returns>A scheduler.Slot.</returns>
    """
    return scheduler.Slot(dict(store.new_slot(favourite=favourite, day='Wednesday'),
                               id=1, label=label, hour=18, minute=0))


def run(world, slot=None, via='episode'):
    """
    <summary>Install the world's JSON-RPC and ask the scheduler for the show.</summary>
    <param name="world">The World to answer from.</param>
    <param name="slot">The slot, default make_slot().</param>
    <param name="via">'episode' to go through _resolve_episode_info and report the tvshowid
    GetEpisodes was asked for, 'helper' to call _favourite_tvshowid and report its answer.</param>
    <returns>The tvshowid used, or None.</returns>
    """
    slot = slot or make_slot()
    real = T.xbmc.executeJSONRPC
    T.xbmc.executeJSONRPC = world.rpc
    try:
        sched = scheduler.EngageScheduler()
        if via == 'helper':
            return sched._favourite_tvshowid(slot, world.fav)
        info = sched._resolve_episode_info(slot)
        if world.episode_asked:
            equal(info and info['episodeid'], 1000 + world.episode_asked[-1],
                  'the episode returned is the one GetEpisodes gave for the chosen show')
            return world.episode_asked[-1]
        return None
    finally:
        T.xbmc.executeJSONRPC = real


def both(make_world, expected, what, slot=None):
    """
    <summary>Run one scenario through the helper and through _resolve_episode_info.</summary>
    <param name="make_world">A callable returning a fresh World.</param>
    <param name="expected">The tvshowid both routes must use.</param>
    <param name="what">What the case checks.</param>
    <param name="slot">The slot, default make_slot().</param>
    """
    equal(run(make_world(), slot, 'helper'), expected, what + ' (helper)')
    equal(run(make_world(), slot, 'episode'), expected, what + ' (GetEpisodes was asked for this show)')


# --- Tests --------------------------------------------------------------------

def test_matching_title_keeps_number():
    """<summary>Requirement 2: a title that matches the favourite's own title keeps N.</summary>"""
    both(lambda: World([(MOVED, FAV_NAME), (REAL, 'Other')], tv_fav()), MOVED, 'matching title keeps N')


def test_match_against_slot_favourite_name():
    """<summary>Requirement 2: the slot's favourite name also counts as a match.</summary>"""
    def world():
        w = World([(MOVED, FAV_NAME)], tv_fav(title='Fav tile text'))
        w.lookup_override = [{'tvshowid': 99, 'title': FAV_NAME}]
        return w
    # Helper only: _resolve_episode_info finds a favourite by the slot's favourite
    # name, so a favourite titled otherwise never reaches it; that slot takes the
    # older missing favourite path instead.
    equal(run(world(), None, 'helper'), MOVED,
          'a match on slot.favourite keeps N without the title lookup (helper)')


def test_match_against_slot_label():
    """<summary>Requirement 2: the slot's label counts when the favourite name differs.</summary>"""
    def world():
        w = World([(MOVED, 'Springfield Stories')], tv_fav(title='Fav tile text'))
        w.lookup_override = [{'tvshowid': 99, 'title': 'Springfield Stories'}]
        return w
    # Helper only, for the reason given in test_match_against_slot_favourite_name.
    equal(run(world(), make_slot(favourite='Evening show', label='Springfield Stories'), 'helper'),
          MOVED, 'a match on slot.label keeps N (helper)')


def test_case_and_spacing_ignored():
    """<summary>Requirement 2: case and surrounding spaces do not stop a match.</summary>"""
    def world():
        w = World([(MOVED, '  the SIMPSONS ')], tv_fav())
        w.lookup_override = [{'tvshowid': 99, 'title': FAV_NAME}]
        return w
    both(world, MOVED, 'case and surrounding spaces still match')


def test_moved_number_switches_to_title_match():
    """<summary>Requirement 3: a different title at N switches to the one show found by title.</summary>"""
    both(lambda: World([(MOVED, 'SilverHawks'), (REAL, FAV_NAME)], tv_fav()), REAL,
         'moved number with the real show findable switches')


def test_missing_show_switches_to_title_match():
    """<summary>Requirement 3: a show N missing from the library switches when the title is findable.</summary>"""
    both(lambda: World([(REAL, FAV_NAME)], tv_fav()), REAL, 'missing show N, title findable, switches')


def test_details_failure_switches_to_title_match():
    """<summary>Requirement 3: a failed details call falls back to the title lookup.</summary>"""
    def world():
        w = World([(MOVED, FAV_NAME), (REAL, FAV_NAME)], tv_fav())
        w.shows = [(REAL, FAV_NAME)]
        w.details_fail = True
        return w
    both(world, REAL, 'a failed GetTVShowDetails switches to the title match')


def test_label_tried_after_favourite_name():
    """<summary>Requirement 3: the slot label is tried when the favourite name finds nothing.</summary>"""
    both(lambda: World([(MOVED, 'SilverHawks'), (REAL, 'Springfield Stories')], tv_fav(title='Fav tile text')), REAL,
         'the label finds the show when the favourite name does not',
         make_slot(favourite='Evening show', label='Springfield Stories'))


def test_nothing_found_keeps_number():
    """<summary>Requirement 4: a different title at N and nothing by title keeps N.</summary>"""
    both(lambda: World([(MOVED, 'SilverHawks')], tv_fav()), MOVED, 'nothing found by title keeps N')


def test_two_shows_same_title_keeps_number():
    """<summary>Requirement 4: two shows with the same title are not chosen between, so N stays.</summary>"""
    both(lambda: World([(MOVED, 'SilverHawks'), (REAL, FAV_NAME), (11, FAV_NAME)], tv_fav()), MOVED,
         'two shows with the title keeps N')


def test_path_field_is_read():
    """<summary>Requirements 3 and 5: the show number is also read from the favourite's path field.</summary>"""
    both(lambda: World([(MOVED, 'SilverHawks'), (REAL, FAV_NAME)], tv_fav(where='path')), REAL,
         'a videodb path held in path switches too')
    both(lambda: World([(MOVED, FAV_NAME)], tv_fav(where='path')), MOVED, 'and keeps N when the title matches')


def test_switch_logs_warning_naming_slot():
    """<summary>Requirement 3: switching logs a warning that names the slot.</summary>"""
    seen = []
    real_log = T.xbmc.log
    T.xbmc.log = lambda msg, level=1: seen.append((level, str(msg)))
    try:
        run(World([(MOVED, 'SilverHawks'), (REAL, FAV_NAME)], tv_fav()), via='helper')
    finally:
        T.xbmc.log = real_log
    warned = [m for level, m in seen if level == T.xbmc.LOGWARNING and (LABEL in m or FAV_NAME in m)]
    check(warned, 'a warning naming the slot is logged on a switch, saw {!r}'.format(seen))


def test_non_tv_favourite_gives_none():
    """<summary>Requirement 5: a favourite that is not a TV show path gives None.</summary>"""
    movie = {'title': FAV_NAME, 'type': 'window', 'window': 'videos',
             'windowparameter': 'videodb://movies/titles/7/', 'path': ''}
    equal(run(World([(REAL, FAV_NAME)], movie), via='helper'), None, 'a movie path gives None')
    media = {'title': FAV_NAME, 'type': 'media', 'path': '/media/example/show.mkv', 'windowparameter': ''}
    equal(run(World([(REAL, FAV_NAME)], media), via='helper'), None, 'a plain file favourite gives None')
    plain = {'title': FAV_NAME, 'type': 'window', 'window': 'videos', 'windowparameter': '', 'path': ''}
    equal(run(World([(REAL, FAV_NAME)], plain), via='helper'), None, 'a favourite with no path gives None')


def test_close_title_keeps_number():
    """
    <summary>A year or a leading "the" on the library title still counts as the
    favourite's show, even when another show has the favourite's exact name.</summary>
    <remarks>FAV-MOVED, 09/12/2026: found in review. Doctor Who (2005) under N must
    not be swapped for a classic series titled exactly Doctor Who.</remarks>
    """
    slot = make_slot(favourite='Doctor Who', label='Doctor Who')
    world = lambda: World([(MOVED, 'Doctor Who (2005)'), (REAL, 'Doctor Who')], tv_fav(title='Doctor Who'))
    equal(run(world(), slot, 'helper'), MOVED, 'a year suffix keeps N (helper)')
    equal(run(world(), slot, 'episode'), MOVED, 'a year suffix keeps N (GetEpisodes was asked for this show)')
    slot = make_slot(favourite='Simpsons', label='Simpsons')
    world = World([(MOVED, 'The Simpsons'), (REAL, 'Simpsons')], tv_fav(title='Simpsons'))
    equal(run(world, slot, 'helper'), MOVED, 'a leading "the" keeps N')


def open_moved(world, slot=None):
    """
    <summary>Call _open_moved_show with the world's JSON-RPC and record the builtins run.</summary>
    <param name="world">The World to answer from.</param>
    <param name="slot">The slot, default make_slot().</param>
    <returns>(what _open_moved_show returned, the builtin commands it ran).</returns>
    """
    ran = []
    real_rpc, real_builtin = T.xbmc.executeJSONRPC, T.xbmc.executebuiltin
    T.xbmc.executeJSONRPC, T.xbmc.executebuiltin = world.rpc, ran.append
    try:
        return scheduler.EngageScheduler()._open_moved_show(slot or make_slot()), ran
    finally:
        T.xbmc.executeJSONRPC, T.xbmc.executebuiltin = real_rpc, real_builtin


def test_watched_show_opens_moved_folder():
    """
    <summary>With no episode left, a moved favourite opens the right show's folder,
    and a favourite still on the right show is left to open itself.</summary>
    <remarks>FAV-MOVED, 09/12/2026: found in review. _play_slot used to open the
    stale favourite, which showed whichever show now held N.</remarks>
    """
    opened, ran = open_moved(World([(MOVED, 'SilverHawks'), (REAL, FAV_NAME)], tv_fav()))
    equal(opened, True, 'a moved favourite is handled here')
    equal(ran, ['ActivateWindow(videos,videodb://tvshows/titles/{}/,return)'.format(REAL)],
          'the folder opened is the show found by title')
    opened, ran = open_moved(World([(MOVED, FAV_NAME)], tv_fav()))
    equal((opened, ran), (False, []), 'a favourite on the right show is left to the favourite')
    movie = {'title': FAV_NAME, 'type': 'window', 'window': 'videos',
             'windowparameter': 'videodb://movies/titles/7/', 'path': ''}
    opened, ran = open_moved(World([(REAL, FAV_NAME)], movie))
    equal((opened, ran), (False, []), 'a movie favourite is left to the favourite')


def main():
    """<summary>Run every test and exit non zero if any check failed.</summary>"""
    for test in (test_matching_title_keeps_number, test_match_against_slot_favourite_name,
                 test_match_against_slot_label, test_case_and_spacing_ignored,
                 test_moved_number_switches_to_title_match, test_missing_show_switches_to_title_match,
                 test_details_failure_switches_to_title_match, test_label_tried_after_favourite_name,
                 test_nothing_found_keeps_number, test_two_shows_same_title_keeps_number,
                 test_path_field_is_read, test_switch_logs_warning_naming_slot,
                 test_non_tv_favourite_gives_none, test_close_title_keeps_number,
                 test_watched_show_opens_moved_folder):
        print('running {}'.format(test.__name__))
        try:
            test()
        except Exception as exc:  # a missing helper or a crash is a failure, not a halt
            T.FAILURES.append('{} raised {}: {}'.format(test.__name__, type(exc).__name__, exc))
            print('FAIL: {}'.format(T.FAILURES[-1]))
    if T.FAILURES:
        print('{} check(s) failed'.format(len(T.FAILURES)))
        return 1
    print('test_favourite_show: all checks passed')
    return 0


if __name__ == '__main__':
    sys.exit(main())
