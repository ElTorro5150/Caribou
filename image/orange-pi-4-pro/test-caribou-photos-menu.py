"""Exercise native photo actions with a fake settings panel and its safeguards."""

import base64
from pathlib import Path
import runpy
import unittest
from urllib.error import HTTPError


MENU = runpy.run_path(str(Path(__file__).with_name("caribou-photos-menu.py")))
PREFIX = "data:image/jpeg;base64,"
JPEG = PREFIX + base64.b64encode(b"\xff\xd8\xffmock\xff\xd9").decode("ascii")


class FakeAPI:
    def __init__(self, count=14):
        self.photos = [{"name": f"Photo {i:02d}.jpg", "bytes": (i + 1) * 2048, "modifiedNs": i}
                       for i in range(count)]
        self.calls = []
        self.preview = JPEG
        self.fail_listing = False
        self.fail_after_delete = False

    def __call__(self, path, payload=None, *, parameters=None):
        self.calls.append((path, payload, parameters))
        if path == MENU["PHOTOS"]:
            if self.fail_listing:
                raise OSError("listing error")
            sort = parameters["sort"]
            key = {"newest": "modifiedNs", "oldest": "modifiedNs", "name": "name", "largest": "bytes"}[sort]
            photos = sorted(self.photos, key=lambda photo: photo[key], reverse=sort in ("newest", "largest"))
            total = len(photos)
            size = MENU["PAGE_SIZE"]
            page = min(parameters["page"], max(0, (total - 1) // size))
            start = page * size
            return {"photos": photos[start:start + size], "total": total, "page": page,
                    "hasMore": start + size < total}
        if path == MENU["PREVIEW"]:
            return {"preview": self.preview}
        if path == MENU["DELETE"]:
            names = [photo["name"] for photo in self.photos]
            name = payload["filename"]
            if name not in names:
                raise HTTPError(path, 404, "missing photo", {}, None)
            if len(names) == 1:
                raise HTTPError(path, 409, "last photo", {}, None)
            if payload["confirmName"] != name:
                raise ValueError("missing confirmation")
            del self.photos[names.index(name)]
            self.fail_listing = self.fail_after_delete
            return {"ok": True, "deleted": name, "count": len(self.photos)}
        raise AssertionError(path)


class PhotoMenuTests(unittest.TestCase):
    def setUp(self):
        self.api = FakeAPI()
        self.state = MENU["initial"]("photos", self.api)

    def tap(self, *actions):
        for action in actions:
            MENU["tap"](self.state, action, self.api)

    def screen(self):
        return MENU["view"](self.state)

    def buttons(self):
        return {row[5]: row for row in self.screen()["buttons"]}

    def delete_calls(self):
        return [call for call in self.api.calls if call[0] == MENU["DELETE"]]

    def test_sorting_and_paging_reset_selection_and_stay_in_bounds(self):
        self.assertEqual(self.api.calls[0], (MENU["PHOTOS"], None, {"page": 0, "sort": "newest"}))
        self.assertEqual(self.buttons()["photo-row-0"][4], "Photo 13.jpg")
        self.assertIn("open-photo-pairing", self.buttons())
        self.assertTrue(self.buttons()["photo-previous"][7])
        self.tap("photo-row-0")
        self.assertEqual(self.api.calls[-1], (MENU["PREVIEW"], None, {"name": "Photo 13.jpg"}))
        self.assertEqual(self.screen()["photoPreview"], JPEG)
        self.tap("photo-next", "photo-next", "photo-next")
        self.assertEqual(self.state["page"], 2)
        self.assertEqual(len(self.state["photos"]), 2)
        self.assertTrue(self.buttons()["photo-next"][7])
        self.assertIsNone(self.screen()["photoPreview"])
        self.tap("photo-sort-oldest")
        self.assertEqual(self.api.calls[-1], (MENU["PHOTOS"], None, {"page": 0, "sort": "oldest"}))
        self.assertEqual(self.buttons()["photo-row-0"][4], "Photo 00.jpg")
        self.tap("photo-sort-name", "photo-sort-largest")
        self.assertEqual(self.state["sort"], "largest")
        self.assertEqual(self.buttons()["photo-row-0"][4], "Photo 13.jpg")

    def test_delete_requires_explicit_confirmation_and_preserves_paging(self):
        self.tap("photo-next", "photo-row-0", "photo-confirm-delete")
        self.assertFalse(self.delete_calls())
        self.tap("photo-delete")
        self.assertTrue(self.screen()["photoConfirm"])
        self.assertEqual(set(self.buttons()), {"photo-cancel-delete", "photo-confirm-delete"})
        self.tap("photo-cancel-delete", "photo-delete")
        self.assertFalse(self.delete_calls())
        self.tap("photo-confirm-delete")
        self.assertEqual(self.delete_calls(), [(MENU["DELETE"], {
            "filename": "Photo 07.jpg", "confirmName": "Photo 07.jpg",
        }, None)])
        self.assertEqual(self.state["page"], 1)
        self.assertIsNone(self.screen()["photoPreview"])
        self.assertFalse(self.screen()["photoConfirm"])
        self.assertEqual(self.screen()["message"], "Photo deleted.")

    def test_safeguard_survives_concurrent_changes(self):
        self.tap("photo-row-0", "photo-delete")
        self.api.photos[:] = [self.api.photos[-1]]
        self.tap("photo-confirm-delete")
        self.assertIn("last one", self.screen()["message"])
        self.assertFalse(self.screen()["photoConfirm"])
        self.tap("photo-row-0", "photo-delete", "photo-confirm-delete")
        self.assertTrue(self.buttons()["photo-delete"][7])
        self.assertEqual(len(self.delete_calls()), 1)
        self.assertEqual(len(self.api.photos), 1)

    def test_last_page_is_clamped_after_its_final_photo_is_deleted(self):
        self.api = FakeAPI(7)
        self.state = MENU["initial"]("photos", self.api)
        self.tap("photo-next", "photo-row-0", "photo-delete", "photo-confirm-delete")
        self.assertEqual(self.state["page"], 0)
        self.assertEqual(len(self.state["photos"]), 6)

    def test_unsupported_preview_stays_out_of_the_render_response(self):
        too_large = b"\xff\xd8\xff" + b"\x00" * MENU["MAX_PREVIEW_BYTES"] + b"\xff\xd9"
        for value in ("https://example.invalid/photo.jpg", PREFIX + "/9j/garbage",
                      PREFIX + base64.b64encode(too_large).decode("ascii")):
            with self.subTest(value=value[:40]):
                self.api.preview = value
                self.tap("photo-row-0")
                self.assertIsNone(self.screen()["photoPreview"])
                self.assertIn("unavailable", self.screen()["message"])
                self.assertFalse(self.buttons()["photo-delete"][7])

    def test_reload_failure_distinguishes_sort_failure_from_completed_deletion(self):
        self.api.fail_listing = True
        self.tap("photo-sort-name")
        self.assertEqual(self.state["sort"], "newest")
        self.assertIn("Could not load", self.screen()["message"])
        self.api.fail_listing = False
        self.api.fail_after_delete = True
        self.tap("photo-row-0", "photo-delete", "photo-confirm-delete")
        self.assertIn("Photo deleted.", self.screen()["message"])
        self.assertFalse(self.screen()["photoConfirm"])
        self.assertFalse(self.state["photos"])

    def test_buttons_fit_and_never_intersect_the_preview_or_each_other(self):
        for action in ("photo-row-0", "photo-delete"):
            self.tap(action)
            for index, (x, y, width, height, *_) in enumerate(rows := self.screen()["buttons"]):
                self.assertTrue(32 <= x < x + width <= 1248 and 270 <= y < y + height < 777)
                for l, t, w, h, *_ in rows[:index] + [(656, 279, 592, 333)]:
                    self.assertTrue(x + width <= l or l + w <= x or y + height <= t or t + h <= y)


if __name__ == "__main__":
    unittest.main()
