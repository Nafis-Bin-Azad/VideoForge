---
name: videoforge-publish
description: Prepare the YouTube title, description, tags and thumbnails of a VideoForge film and hand over a complete package.
---

# Prepare the YouTube page

VideoForge prepares everything and uploads nothing. Publishing is the user's decision and action.

1. The narration must be recorded, because the chapter times come from it. Run `write_youtube_page`. It writes three titles, a description with chapters and sources, and tags.
2. Run `make_thumbnails`. It draws three different pictures at 1280 x 720 and sets a few words on each.
3. Read the result in `settings.publish` from `get_project`: `titles`, `title`, `description`, `tags`, `thumbnails`, `thumbnail`.
4. Show the user the titles and thumbnails. Let them choose. The words on a thumbnail can be changed in the **YouTube** workspace without a new drawing.
5. Run `export_video` last. The export folder then also has `publish.txt`, `thumbnail` and `thumbnails`.

To correct texts, use `edit_project` with the **whole** `publish` object: read it, change one field, send it back. A title has at most 100 characters, a description 5,000.

Check before handing over:

- Title and thumbnail promise only what the film shows.
- Names, dates and numbers match the sources.
- Chapters start at 0:00.
- The line that says AI was used is still there. The LTX licences and YouTube may require it.
- The models in the film allow this use. See `license` in `list_models`. MiniMax H3 clips may not be shown in the EU, the UK, the USA or South Korea without a separate licence.

Running `write_youtube_page` again replaces the description, tags and title ideas. A title the user chose stays. Run it again if the film gets longer or shorter afterwards, because the chapter times change.
