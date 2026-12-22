-- Test helper for the YouTube part of thumbfast (loaded by tests/run_tests.py).
-- It plays the role of yt-dlp and of the UI (uosc):
--   * on load: keeps the YouTube address as "path" but plays a local file and
--     puts fake yt-dlp JSON (local storyboard sheets) into
--     user-data/mpv/ytdl/json-subprocess-result, like ytdl_hook does;
--   * checks that the storyboard sheets are converted, then asks thumbfast for
--     thumbnails at two positions (run_tests.py checks the tiles in the log).
-- Results go to the JSON file named by THUMBFAST_TEST_RESULT.
local utils = require "mp.utils"

local result_path = os.getenv("THUMBFAST_TEST_RESULT")
local json_path = os.getenv("THUMBFAST_TEST_JSON")
local stream = os.getenv("THUMBFAST_TEST_STREAM")
local mode = os.getenv("THUMBFAST_TEST_MODE") or "normal"

local result = {mode = mode, pid = utils.getpid(), steps = {}}
local function save()
    local f = assert(io.open(result_path, "w"))
    f:write(utils.format_json(result))
    f:close()
end
local function step(name, ok, extra)
    result.steps[#result.steps + 1] = {name = name, ok = ok, info = extra}
    save()
end

mp.add_hook("on_load", 50, function()
    if not mp.get_property("path", ""):match("^https://") then return end
    local f = assert(io.open(json_path, "r"))
    local text = f:read("*a")
    f:close()
    mp.set_property_native("user-data/mpv/ytdl/json-subprocess-result",
        {status = 0, stdout = text, stderr = "", error_string = ""})
    mp.set_property("stream-open-filename", stream)
end)

local info = nil
mp.register_script_message("thumbfast-info", function(j) info = utils.parse_json(j) end)

-- same paths as in thumbfast.lua
local pid = tostring(utils.getpid())
local is_windows = mp.get_property("platform") == "windows"
local tmp_dir = is_windows and (os.getenv("TEMP") or os.getenv("TMP") or ".") or "/tmp"
local cache_root = mp.command_native({"expand-path", "~~cache/thumbfast-storyboards"})
if not (cache_root:match("^/") or cache_root:match("^%a:[/\\]") or cache_root:match("^[/\\][/\\]")) then
    cache_root = tmp_dir .. "/thumbfast-storyboards"
end
local cache_dir = cache_root .. "/" .. pid
result.cache_dir = cache_dir

local function files(dir, pattern)
    local out = {}
    for _, name in ipairs(utils.readdir(dir, "files") or {}) do
        if name:match(pattern) then
            local fi = utils.file_info(dir .. "/" .. name)
            out[#out + 1] = {name = name, size = fi and fi.size or -1}
        end
    end
    return out
end

-- wait until check() returns a value (or time runs out), then continue
local function wait_for(timeout, check, done)
    local start = mp.get_time()
    local timer
    timer = mp.add_periodic_timer(0.1, function()
        local v = check()
        if v or mp.get_time() - start > timeout then
            timer:kill()
            done(v, mp.get_time() - start)
        end
    end)
end

local function finish()
    result.finished = true
    save()
    mp.command("quit")
end

local SHEET_SIZE = 800 * 450 * 4

mp.register_event("file-loaded", function()
    if not mp.get_property("path", ""):match("^https://") then return end
    wait_for(5, function() return info and info.width and info.width > 0 and info end, function(i)
        step("thumbfast is active", i ~= nil and not i.disabled, i)
        if not i then return finish() end
        -- 1) storyboard sheets are converted right after loading
        wait_for(20, function()
            local ok = 0
            for _, f in ipairs(files(cache_dir .. "/1", "^sheet%-%d+%.bgra$")) do
                if f.size == SHEET_SIZE then ok = ok + 1 end
            end
            return ok == 2 and ok
        end, function(v, t)
            step("2 storyboard sheets converted", v == 2,
                 {seconds = t, files = files(cache_dir .. "/1", ".")})
            -- 2) hover at 5 s (sheet 1), then at 15 s (sheet 2)
            mp.commandv("script-message-to", "thumbfast", "thumb", "5", "100", "100")
            mp.add_timeout(0.5, function()
                mp.commandv("script-message-to", "thumbfast", "thumb", "15", "120", "100")
                mp.add_timeout(0.5, function()
                    mp.commandv("script-message-to", "thumbfast", "clear")
                    finish()
                end)
            end)
        end)
    end)
end)
