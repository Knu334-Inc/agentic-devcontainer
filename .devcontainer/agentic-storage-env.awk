# Read/rewrite only literal storage settings. Never evaluate dotenv as shell.
# Accept a conservative subset of Compose dotenv syntax; ambiguous records
# stop before Docker runs. Preserve unrelated records, including quoted values.
BEGIN {
  n=5
  keys[1]="AGENTIC_STORAGE_VOLUME"; keys[2]="AGENTIC_PROJECT_ID"
  keys[3]="AGENTIC_STORAGE_UID"; keys[4]="AGENTIC_STORAGE_GID"; keys[5]="AGENTIC_WORKSPACE_BASENAME"
  want[keys[1]]=volume; want[keys[2]]=project
  want[keys[3]]=uid; want[keys[4]]=gid; want[keys[5]]=workspace
  for(i=1;i<=n;i++) known[keys[i]]=1
  sq=sprintf("%c",39); bom=sprintf("%c%c%c",239,187,191)
  # Compose also trims U+0085 and U+00A0 after the assignment separator.
  # Refuse them there rather than risk missing an opening quote.
  nel=sprintf("%c%c",194,133); nbsp=sprintf("%c%c",194,160)
}
function die(msg) { print "Storage .env: " msg > "/dev/stderr"; failed=1; exit 2 }
function trim(v) { sub(/^[ \t\r\f\v]+/,"",v); sub(/[ \t\r\f\v]+$/,"",v); return v }
# Locate the closing quote; escaped quotes do not end a multiline value.
function quoted_end(v,q,start,   i,c) {
  for(i=start;i<=length(v);i++){
    c=substr(v,i,1)
    if(c=="\\" && i<length(v)){i++;continue}
    if(c==q)return i
  }
  return 0
}
function suffix(v) {
  v=trim(v)
  if(v!="" && v !~ /^#/) die("multiple or unsupported statements on one line; file unchanged")
  return v
}
{
  original=$0
  cr=(original ~ /\r$/)?"\r":""
  line=original; sub(/\r$/,"",line)
  prefix=""
  if(NR==1 && substr(line,1,3)==bom){prefix=bom;line=substr(line,4)}
  if(continued!=""){
    j=quoted_end(line,continued,1)
    if(j){suffix(substr(line,j+1));continued=""}
    if(mode=="write") print original
    next
  }
  line=trim(line)
  if(line=="" || line ~ /^#/){
    if(mode=="write") print original
    next
  }
  if(line ~ /^export[ \t\f\v\r]+/) sub(/^export[ \t\f\v\r]+/,"",line)
  if(!match(line,/^[A-Za-z0-9_.\[\]-]+/)) die("unsupported assignment syntax; file unchanged")
  key=substr(line,1,RLENGTH); rest=trim(substr(line,RLENGTH+1))
  if(key=="COMPOSE_ENV_FILES" || key=="COMPOSE_DISABLE_ENV_FILE") die("unsupported Compose env-file override " key)
  if(rest !~ /^[=:]/){
    if(rest!="" || key=="export" || key in known) die("unsupported or inherited assignment; file unchanged")
    if(mode=="write") print original
    next
  }
  rest=substr(rest,2);sub(/^[ \t\r\f\v]*/,"",rest)
  if(substr(rest,1,2)==nel || substr(rest,1,2)==nbsp) die("unsupported whitespace after assignment; file unchanged")
  q=substr(rest,1,1)
  if(!(key in known)){
    if(q==sq||q=="\""){
      j=quoted_end(rest,q,2)
      if(!j) continued=q
      else suffix(substr(rest,j+1))
    }
    if(mode=="write") print original
    next
  }
  if(seen[key]++) die("duplicate setting " key)
  comment=""
  if(q==sq||q=="\""){
    j=quoted_end(rest,q,2)
    if(!j) die("multiline storage setting " key)
    val=substr(rest,2,j-2);comment=suffix(substr(rest,j+1))
  } else {
    val=rest
    # Compose's unquoted inline-comment delimiter is a literal space + #.
    if(match(val,/ #/)){comment=trim(substr(val,RSTART));val=substr(val,1,RSTART-1)}
    val=trim(val)
  }
  if(val!="" && val !~ /^[A-Za-z0-9_.-]+$/) die("nonliteral value for " key)
  if(mode=="read") print key "=" val
  else if(val==want[key]) print original
  else print prefix key "=" want[key] (comment==""?"":" " comment) cr
}
END {
  if(failed) exit 2
  if(continued!="") die("unterminated quoted value; file unchanged")
  if(mode=="write") for(i=1;i<=n;i++) if(!seen[keys[i]]) print keys[i] "=" want[keys[i]] cr
}
