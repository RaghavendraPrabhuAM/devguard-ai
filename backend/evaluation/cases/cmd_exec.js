const { exec } = require("child_process");

function thumbnail(file, cb) {
  exec("convert " + file + " -resize 64x64 thumb.png", cb);
}

module.exports = { thumbnail };
