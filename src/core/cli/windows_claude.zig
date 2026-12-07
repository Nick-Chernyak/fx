//! Launch the local Claude connection in front of this same fx executable.
const std = @import("std");

pub fn run(io: std.Io, alloc: std.mem.Allocator, args: []const [:0]const u8) !u8 {
    var arena = std.heap.ArenaAllocator.init(alloc);
    defer arena.deinit();
    const scratch = arena.allocator();
    const exe = try std.process.executablePathAlloc(io, scratch);
    const parent = std.Io.Dir.path.dirname(exe) orelse return error.InvalidExecutablePath;
    const helper_dir = try std.Io.Dir.path.join(scratch, &.{ parent, "fx-claude" });
    const python_file = try std.Io.Dir.path.join(scratch, &.{ helper_dir, "python.path" });
    const python_raw = try std.Io.Dir.cwd().readFileAlloc(io, python_file, scratch, .limited(32768));
    const python = std.mem.trim(u8, python_raw, " \t\r\n");
    if (!std.Io.Dir.path.isAbsolute(python) or
        !std.ascii.eqlIgnoreCase(std.Io.Dir.path.basename(python), "python.exe"))
        return error.InvalidPythonPath;
    const helper = try std.Io.Dir.path.join(scratch, &.{ helper_dir, "fx_claude_windows.py" });
    var argv: std.ArrayList([]const u8) = .empty;
    try argv.appendSlice(scratch, &.{ python, "-I", "-B", helper, "--fx", exe });
    for (args) |arg| try argv.append(scratch, arg);
    var child = try std.process.spawn(io, .{ .argv = argv.items });
    errdefer child.kill(io);
    return switch (try child.wait(io)) {
        .exited => |code| code,
        else => 1,
    };
}
