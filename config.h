/* Read for an explicit query, menu confirmation or survey. Do not retain the file object or mutate a
 * running print's layout. The stock file object includes a sector buffer. */
extern int file_open(void *file,const char *path,unsigned mode);
extern int file_read(void *file,void *buf,unsigned count,unsigned *done);
extern int file_close(void *file);
extern float __aeabi_i2f(int value);

static unsigned previous(void) {
	return SLOT[0]==TEN && valid()?profile():10;
}

/* ASCII key=value, LF or CRLF. Read one byte beyond the allowed size so
 * an oversized file can never be accepted as a valid prefix. */
STAGE unsigned parse_config(const u8 *p,unsigned length) {
	unsigned grid=0, rim=0;
	if (length>64) return 0;
	const u8 *end=p+length;
	while (p<end) {
		const u8 *key=p;
		while (p<end && *p!='=') p++;
		if (p==end) return 0;
		unsigned size=p-key;
		p++;
		unsigned value=0;
		while (p<end && *p>='0' && *p<='9') {
			value=value*10+(*p++-'0');
			if (value>99) return 0;
		}
		if (size==4 && key[0]=='g' && key[1]=='r' && key[2]=='i' && key[3]=='d' &&
			!grid && value>=5 && value<=10) grid=value;
		else if (size==3 && key[0]=='r' && key[1]=='i' && key[2]=='m' &&
			!rim && value==89) rim=16;
		else return 0;
		if (p==end) break;
		if (*p=='\r') p++;
		if (p==end || *p++!='\n') return 0;
	}
	return grid?grid|rim:0;
}

STAGE unsigned configured(void) {
	u32 file[0x234/4];
	u8 buf[65];
	unsigned done=0, layout=0;
	int result=file_open(file,"1:/Q5.CFG",1);
	if (result==4 || result==12) {
		output(result==4?"Q5: Q5.CFG absent":"Q5: SD drive unavailable");
		layout=previous();
	} else if (!result) {
		int error=file_read(file,buf,sizeof(buf),&done);
		if (!file_close(file) && !error) layout=parse_config(buf,done);
	}
	if (!layout) output("Q5: Q5.CFG error");
	else suffix(layout&16?"Q5 rim=89 grid=":"Q5 grid=",__aeabi_i2f(layout&15),0);
	return layout;
}
