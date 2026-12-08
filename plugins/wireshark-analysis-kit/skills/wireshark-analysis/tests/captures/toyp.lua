-- テスト用の独自のプロトコル TOYP を、tshark に読ませる Lua ディセクタ。
-- 形は toyp_spec.md に書いてある。UDP の 40100 番で使う。
local toyp = Proto("toyp", "TOYP Test Protocol")
local types = {[1] = "REPORT", [2] = "ACK", [3] = "ERROR"}
local f_magic = ProtoField.string("toyp.magic", "Magic")
local f_type = ProtoField.uint8("toyp.type", "Type", base.DEC, types)
local f_seq = ProtoField.uint16("toyp.seq", "Sequence", base.DEC)
local f_temp = ProtoField.int16("toyp.temp", "Temperature (0.1 C)", base.DEC)
local f_name = ProtoField.string("toyp.name", "Name")
local f_code = ProtoField.uint8("toyp.code", "Error Code", base.DEC)
toyp.fields = {f_magic, f_type, f_seq, f_temp, f_name, f_code}

function toyp.dissector(buf, pinfo, tree)
  if buf:len() < 5 then return 0 end
  local kind = buf(2, 1):uint()
  pinfo.cols.protocol = "TOYP"
  pinfo.cols.info = (types[kind] or "UNKNOWN") .. " seq=" .. buf(3, 2):uint()
  local t = tree:add(toyp, buf())
  t:add(f_magic, buf(0, 2))
  t:add(f_type, buf(2, 1))
  t:add(f_seq, buf(3, 2))
  if kind == 1 and buf:len() >= 7 then
    t:add(f_temp, buf(5, 2))
    t:add(f_name, buf(7))
  elseif kind == 3 and buf:len() >= 6 then
    t:add(f_code, buf(5, 1))
  end
  return buf:len()
end

DissectorTable.get("udp.port"):add(40100, toyp)
