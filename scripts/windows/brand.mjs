import fs from 'node:fs'
import * as P from 'pe-library'
import * as R from 'resedit'
const [src, ico, dest, version] = process.argv.slice(2)
const [major, minor, patch] = version.split('.').map(Number)
const pe = P.NtExecutable.from(fs.readFileSync(src), {ignoreCert:true})
const res = P.NtExecutableResource.from(pe)
const icon = R.Data.IconFile.from(fs.readFileSync(ico))
const group = R.Resource.IconGroupEntry.fromEntries(res.entries)[0]
R.Resource.IconGroupEntry.replaceIconsForResource(res.entries, group.id, group.lang, icon.icons.map(e=>e.data))
const vi = R.Resource.VersionInfo.fromEntries(res.entries)[0]
vi.setStringValues({lang:1033, codepage:1200}, {
  CompanyName:'FateLoom Contributors', FileDescription:'织命录 FateLoom',
  ProductName:'FateLoom', OriginalFilename:'FateLoom.exe', InternalName:'FateLoom',
  LegalCopyright:'Copyright © 2026 FateLoom Contributors. Electron and Chromium notices included.'
})
vi.setFileVersion(major,minor,patch,0,1033)
vi.setProductVersion(major,minor,patch,0,1033)
vi.outputToResourceEntries(res.entries)
res.outputResource(pe)
fs.writeFileSync(dest,Buffer.from(pe.generate()))
